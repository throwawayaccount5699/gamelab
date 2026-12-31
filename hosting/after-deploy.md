# Right after a deployment of the hosted copy

Run these in order after the first deployment, and again after any change at Cloudflare (WEB-15). Nothing here prints the
domain, the token or the name of the folder. The local tests use stand-ins for D1, the asset store and the runtime
(`hosting/worker/check.mjs`); these checks ask the real ones. `curl` runs without `-S`, because its error text names the host: the
code `000` means no answer.

```sh
WORK=...                                  # the work folder
H=$(cat "$WORK/keys/site.host"); T=$(mktemp -d)
get() { curl -s -o "$T/body" -D "$T/head" -w '%{http_code}\n' "https://$H$1"; }
```

**Take it down** when a check says so: `.venv/bin/python -m tools.web takedown`, in the repository. It deletes our Worker
only, and asks for the passphrase of the stored token, nothing else. It needs `cloudflare.account` of `WORK/keys/`, that token
(`scripts/vault.py put cloudflare`) and the installed wrangler. **When it fails**, by hand: Cloudflare's dashboard, Workers & Pages, `stage-browser`, Settings, Delete. Then
`get /account` must no longer answer from the Worker. With `--database` the passkeys go too, and every device registers again
afterwards.

**An error from `takedown` does not mean that the Worker is still there**: wrangler cleans up after deleting it, and a cleanup request
that fails ends the command with an error. Only a missing right to the KV namespaces does not: wrangler warns and ends normally (READ IN
CODE, 4.177.0). Check with `get /account` and in the dashboard's list of Workers.

**The way back.** If an earlier Worker had the names, the first publish took them from it without asking; its code and data stay.
Dashboard, Workers & Pages: in `stage-browser`, Settings, Domains & Routes, remove both names; in the earlier Worker, the same place,
Add, Custom Domain, once for each name. Then compare the DNS records with the note of section 0 and put back what is missing.

## 0. Before the first publish: note the DNS records

The first publish may replace the DNS records of the domain and of its `www` name, and nothing here keeps the old ones. Dashboard, the
domain, DNS, Records: write down type, name, content and proxy status of every record of both names, in the work folder, never in
the repository.

## 1. A private address without a session (first, before anyone is told the address)

```sh
get /no-such-page; cp "$T/body" "$T/refusal"
for a in / /account /auth/device /stage/1 /search '/search?q=a' /search/titles.json /lore/unlisted /modes /p/000.bin \
         /00000000000000000000000000000000/p/000.bin; do printf '%s ' "$a"; get "$a"; cmp "$T/body" "$T/refusal"; done
```

Right: `401` each time, and `cmp` prints nothing. The files served without the Worker would show here as `404`. **Limit: one single other answer.** A `200` on any of them, or another body
with a `401`, takes the site down at once. Cloudflare's own error page (`1xxx`, `429`, `5xx`) shows nothing private: find the
cause, and take the site down if it stays for 10 minutes.

Also `grep -i '^cache-control\|^cf-cache-status' "$T/head"`: `no-store`, and no `HIT`. A `HIT` takes the site down.

Then the key of the stored files: `w secret list --name stage-browser`, with the function `w` of
docs/web/README.md, "Set up once". It must name `ASSET_KEYS` and shows no value. **Limit:** the name is missing, or a value is shown anywhere. Missing, every address answers
`500` and nothing private shows: publish again. A value that was shown is exposed: take the site down and publish with a new key.

Then, after **every** deployment, the first requests that open a stored file. A Worker that has just started pays more CPU time
for them than later (`check.mjs` prints both), and above the limit Cloudflare answers with error 1102. 20 public pages:

```sh
python3 -c 'import json,sys; a=[r[1] for r in map(json.loads,open(sys.argv[1])) if r[0]=="public" and r[1].startswith("/lore/")]
print(*a[::max(1,len(a)//20)][:20],sep="\n")' "$WORK/hosting/addresses.jsonl" |
while read -r a; do printf '%s ' "$a"; get "$a"; grep -oE -m1 'error code: 1102|Worker exceeded resource limits' "$T/body"; done
```

Right: `200` 20 times and no line about 1102. **Limit:** 1102 on 2 of the 20, or on any when the same command runs again at once.
Nothing private shows then, the page only fails: the site may stay up while the cause is looked for with section 3.

## 2. The replies that are sent packed

A stored reply of 64 KiB or more leaves the Worker as gzip. One large public page shows it without a session:

```sh
A='/lore/talk/0/-?page=8&g=f'             # any public address whose stored size is 64 KiB or more
curl -s --compressed "https://$H$A" | shasum -a 256
curl -s "https://$H$A" | shasum -a 256    # a client that does not take gzip
grep -F "\"$A\"" "$WORK/hosting/addresses.jsonl" | grep public    # the line of that address holds the right sum
```

Right: both sums are the one in the list. Then, signed in, `/search` in a browser finds a title.
**Limit:** the first sum or the search is wrong: publish again without packed replies (`LARGE` in `src/packs.mjs`), the site may
stay up, because nothing private is shown. Only the second sum is wrong: browsers are not affected, record it.

## 3. CPU time: a large page, `/search`, a sign-in

On Cloudflare's free plan a request gets 10 ms, with "some built-in flexibility" for a Worker that rarely passes it; above that the client
gets error 1102 (developers.cloudflare.com/workers/platform/limits). Do each action 20 times in a clock minute of its own, with
nothing else open, and note the minute (UTC):

1. signed in, the largest stage or lore page of the list (reload);
2. signed in, `/search/titles.json` (reload), the largest reply there is;
3. sign out at `/auth/device`, sign in: 3 times a minute, for 7 minutes. More runs into our own limit of 10 requests.

Then read the figures: dashboard, our Worker, Metrics, CPU time P50 and P99, and Errors by outcome. Or, with a token that has
the right to read the account's analytics (the deploy token does not):

```sh
cpu() {  # cpu START END, both as `date -u +%FT%TZ` prints them
  python3 -c 'import json,sys; q="query($a:string,$s:string,$e:string){viewer{accounts(filter:{accountTag:$a}){workersInvocationsAdaptive(limit:100,filter:{scriptName:\"stage-browser\",datetime_geq:$s,datetime_leq:$e}){sum{requests errors}quantiles{cpuTimeP50 cpuTimeP99}dimensions{status}}}}}"
print(json.dumps({"query":q,"variables":dict(zip("ase",sys.argv[1:]))}))' "$(cat "$WORK/keys/cloudflare.account")" "$1" "$2" |
  curl -sS https://api.cloudflare.com/client/v4/graphql -H 'Content-Type: application/json' -d @- \
    -H @<(printf 'Authorization: Bearer %s' "$(cat "$WORK/keys/cloudflare.analytics")")
}
```

The query's times are in microseconds (ASSUMED: the documentation names no unit; compare once with the dashboard).

| | Right | Limit |
|---|---|---|
| large page | P50 under 5 ms, P99 under 10 ms | 2 of 20 end in error 1102 |
| `/search/titles.json` | the same | the same |
| sign-in | the same | the same |

At a limit the site shows nothing private, it only fails: take it down when the sign-in passes its limit (nobody can get in),
and keep it up for a page while the cause is fixed. P50 above 10 ms on any of the three is a limit too: the flexibility is for
rare cases.
