// What a drawn page may hold, and every page with its fixture. Needs the bundle: run scripts/webui_build.py first.
//     node --test 'webui/test/*.test.mjs'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'
import { createElement as h } from 'react'
import bundle from '../dist/render.cjs'

const { render, pages, Board, DataTable, Meter, PageHead, Pager, State, Tower } = bundle
const here = path => new URL(path, import.meta.url)
const shell = { audience: 'site', hosted: false, current: '/', section: '/', banners: [] }

/** A page of one element, drawn as a real page is. */
const draw = (element, more) => render({ page: 'Try', title: 'Try', shell, props: {}, ...more }, { Try: { default: () => element, shape: {} } })
const refused = (element, message) => assert.throws(() => draw(element), { message: `Try: ${message}` })
const raw = html => h('div', { dangerouslySetInnerHTML: { __html: html } })

test('a style attribute and a style tag are refused', () => {
  refused(h('p', { style: { color: 'red' } }), 'a style attribute on <p>')
  refused(raw('<b class="a" STYLE=color:red>x</b>'), 'a style attribute on <b>')
  refused(h('style', null, 'p{}'), 'a <style> tag')
})

test('an inline script is refused, a script file of the site is not', () => {
  refused(raw('<script>alert(1)</script>'), 'an inline script')
  refused(raw('<script src="/static/a.js">alert(1)</script>'), 'an inline script')
  assert.match(draw(raw('<script src="/static/a.js" defer></script>')), /<script src="\/static\/a.js" defer><\/script>/)
})

test('an event handler is refused', () => {
  refused(raw('<button onclick="go()">x</button>'), 'a handler onclick on <button>')
  refused(raw("<img alt='>' src='/a' onerror=go()>"), 'a handler onerror on <img>')
})

test('an address that is not of this site is refused', () => {
  for (const to of ['https://other.example/', '//other.example/a', '/\\other.example', '/\t/other.example', 'javascript:go()', 'data:x', 'page'])
    refused(raw(`<a href="${to}">x</a>`), `an address outside the site in href on <a>: ${JSON.stringify(to)}`)
  refused(h('img', { src: 'http://other.example/a.png', loading: 'lazy' }), 'an address outside the site in src on <img>: "http://other.example/a.png"')
  refused(raw('<img srcset="/a 1x, //other.example/b 2x">'), 'an address outside the site in srcset on <img>: "//other.example/b 2x"')
  refused(raw('<form action="//other.example">'), 'an address outside the site in action on <form>: "//other.example"')
  for (const to of ['/', '/lore?g=f&s=1', '?page=2', '#top', '']) draw(h('a', { href: to }))
})

test('the svg namespace is allowed', () => {
  assert.match(draw(h('svg', { xmlns: 'http://www.w3.org/2000/svg' }, h('path', { d: 'M0 0' }))), /xmlns="http:\/\/www.w3.org\/2000\/svg"/)
})

test('a text that only talks about such things is drawn', () => {
  assert.match(draw(h('p', { title: 'x style="a" > onclick=b' }, 'set style="a" at https://other.example/')), /https:\/\/other.example/)
})

test('an error names the page and the path', () => {
  const Try = { default: () => h('p'), shape: { steps: [{ href: 'text' }] } }
  const doc = { page: 'Try', title: 'Try', shell, props: { steps: [{}] } }
  assert.throws(() => render(doc, { Try }), { message: 'Try: doc.props.steps[0].href is missing' })
  assert.throws(() => render({ ...doc, props: { steps: [] }, shell: { ...shell, audience: 'all' } }, { Try }),
    { message: 'Try: doc.shell.audience: expected one of site, public, got "all"' })
  assert.throws(() => render({ ...doc, page: 'constructor' }, { Try }), { message: 'constructor: no such page in webui/src/pages' })
  assert.throws(() => render({ ...doc, props: {} }, { Try: { default: Try.default } }), /^Error: Try: doc.props: the shape names no known type/)
  assert.throws(() => render({ ...doc, props: {} }, { Try: { default: () => { throw new Error('broken') }, shape: {} } }), { message: 'Try: broken' })
})

test('the shell: one nav for each audience, and only the site has a form', () => {
  const site = draw(h('p'))
  assert.deepEqual([site.match(/<nav /g).length, site.match(/<nav data-nav="site">/g).length], [1, 1])
  assert.equal(site.match(/<form class="search"[^>]* action="\/search"/g).length, 2)  // one in More for a phone, one in the bar; the sheet shows one
  const open = draw(h('p'), { shell: { ...shell, audience: 'public', section: '' } })
  assert.match(open, /<nav data-nav="public"><a href="\/lore">Lore<\/a><a href="\/glossary">Glossary<\/a><a href="\/">Sign in<\/a><\/nav>/)
  assert.doesNotMatch(open, /<form/)
})

const nav = more => draw(h('p'), { shell: { ...shell, ...more } }).match(/<nav.*<\/nav>/)[0]

test('the bar has five entries in order, and More holds the rest', () => {
  const [bar, more] = nav().split('<summary>More</summary>')
  const links = html => [...html.matchAll(/<a href="([^"]*)"/g)].map(m => m[1])
  assert.deepEqual(links(bar), ['/', '/today', '/upgrades', '/account'])
  assert.deepEqual(links(more), ['/modes', '/lines', '/heroes', '/stats', '/synergy', '/guide', '/glossary', '/lore'])
})

test('one link is marked: the page itself, or its section for a page below it', () => {
  const marks = more => nav(more).match(/<a [^>]*aria-current[^>]*>/g)
  assert.deepEqual(marks({ current: '/today', section: '/today' }), ['<a href="/today" aria-current="page">'])
  assert.deepEqual(marks({ current: '/hero/1', section: '/heroes' }), ['<a href="/heroes" aria-current="true">'])
  assert.deepEqual(marks({ audience: 'public', current: '/lore/cases', section: '/lore' }), ['<a href="/lore" aria-current="true">'])
  assert.equal(marks({ current: '/search', section: '' }), null)
})

test('the search of a hosted copy says that it reads titles only', () => {
  assert.match(nav({ hosted: true }), /placeholder="Search titles" aria-label="Search the titles of the pages"/)
  assert.doesNotMatch(nav(), /titles/)
})

test('what is out of date is one plain line, and the reasons are in its fold', () => {
  const html = draw(h(PageHead, { title: 'Try' }), { shell: { ...shell, banners: ['pack <b>', 'index old'] } })
  assert.match(html, /<h1>Try<\/h1><details class="stale"><summary>Some of this may be out of date\. <u>Why\?<\/u><\/summary><p>pack &lt;b&gt;<\/p><p>index old<\/p><\/details>/)
  assert.doesNotMatch(draw(h(PageHead, { title: 'Try' })), /class="stale"/)
})

test('a small table names each value for a phone, a larger one has a box of its own', () => {
  const table = n => draw(h(DataTable, { head: Array.from({ length: n }, (_, i) => ({ label: `C${i}`, number: i === 1 })), rows: [Array(n).fill('v')] }))
  assert.match(table(2), /<table class="data small"><thead><tr><th scope="col">C0<\/th><th scope="col" class="n">C1<\/th>/)
  assert.match(table(2), /<td data-label="C0">v<\/td><td class="n" data-label="C1">v<\/td>/)
  assert.match(table(5), /<div class="wide"><table class="data"><thead>/)
})

test('a pager has no address for a page that does not exist', () => {
  const pager = props => draw(h(Pager, props)).split('</nav>')[1]
  const middle = pager({ page: 2, last: 12, previous: '?page=1', next: '?page=3', jumps: [{ page: 1, href: '?page=1' }, { page: 12, href: '?page=12' }] })
  assert.match(middle, /<div class="pager" role="group" aria-label="Pages"><a href="\?page=1">Previous<\/a><span>Page 2 of 12<\/span><a href="\?page=3">Next<\/a><span class="numbers"><a href="\?page=1" aria-label="Page 1">1<\/a>/)
  assert.doesNotMatch(pager({ page: 1, last: 1, jumps: [] }), /<a/)
})

const fixture = name => JSON.parse(readFileSync(here(`fixtures/${name}.json`), 'utf8'))

test('a live Home looks again by itself, a hosted one reads its dates by the clock of the reader', () => {
  const doc = fixture('Home')
  const scripts = html => [...html.matchAll(/<script src="([^"]*)"/g)].map(m => m[1])
  const live = render(doc)
  assert.deepEqual(scripts(live), ['/static/live.js'])
  assert.match(live, /<div id="live" class="home" data-refresh="30">/)
  assert.doesNotMatch(live, /data-when|data-at/)
  doc.props.hosted = true
  doc.props.day = { title: 'Planned for 4 Oct', at: 86400, next: true }
  doc.props.waiting = 0
  doc.props.fresh = { ...doc.props.fresh, line: [{ text: 'Copy of ' }, { text: '4 Oct', at: 86400 }], later: 86400 }
  const copy = render(doc)
  assert.deepEqual(scripts(copy), ['/static/when.js'])
  assert.doesNotMatch(copy, /data-refresh/)
  assert.match(copy, /Copy of <span data-when="age" data-at="86400">4 Oct<\/span>/)
  assert.match(copy, /<span data-when="later" data-at="86400" hidden=""> Bosses and floors may have changed since\.<\/span>/)
  assert.match(copy, /<h2 data-when="day" data-at="86400" data-say="Do now">Planned for 4 Oct<\/h2>/)
  assert.match(copy, /<a href="\/today" data-when="next" data-href="\/today#tomorrow" data-at="86400" data-say="Today&#x27;s targets" hidden="">/)
  assert.match(live, /<h2 class="unseen" data-say="Do now">Do now<\/h2>/)
})

test('Home: a button in each step, the first team in the picture, and a part that cannot be shown says so', () => {
  const doc = fixture('Home')
  const full = render(doc)
  assert.equal(full.match(/>See (the formation|it on Today)</g).length, 2)
  assert.match(full, /<b>Bramble\u00adwright<\/b>/)
  assert.equal(full.match(/<ul class="party">/g).length, 2)  // the plain, and the boss that has a team
  assert.equal(full.match(/<h1[ >]/g).length, 1)
  assert.match(full, /<img src="\/art\/unit\/9" alt="Gloomtoad"/)
  Object.assign(doc.props.steps[1], { kind: 'play', team: [{ name: 'Second One' }] })
  assert.match(render(doc), /Second One\./)
  delete doc.props.season.days
  assert.match(render(doc), /The end of the season<\/h2>/)
  Object.assign(doc.props, { panel: null, panel_broken: true, ends: null, ends_broken: true, steps: [], said: 'No team to play yet.' })
  const html = render(doc)
  assert.equal(html.match(/This part could not be shown\./g).length, 2)
  assert.match(html, /No team to play yet\. <a href="\/today">/)
  assert.doesNotMatch(html, /Steps go|class="party"/)
})

test('a meter is drawn with attributes: done, then how far it goes, and never past its end', () => {
  const bar = meter => [...draw(h(Meter, meter)).matchAll(/<rect class="(\w+)" width="([\d.]+)"/g)].map(m => [m[1], Number(m[2])])
  assert.deepEqual(bar({ done: 1, cap: 3, reach: 2 }), [['reach', 66.67], ['done', 33.33]])
  assert.deepEqual(bar({ done: 5, cap: 4, reach: null }), [['reach', 100], ['done', 100]])
  assert.deepEqual(bar({ done: 0, cap: 0 }), [])
  const tower = more => draw(h(Tower, { name: 'Test', href: '/modes', state: 'closed', closed: 'Closed on 4 Oct', ...more }))
  assert.match(tower({ meter: { done: 2, cap: 8, reach: 5 } }), /class="void" width="100" height="37.5"><\/rect><rect class="reach" y="37.5" width="100" height="37.5"/)
  assert.match(tower({}), /class="void" width="100" height="100"><\/rect><\/svg>/)
  assert.match(tower({}), /Closed on 4 Oct/)
})

test('only a page behind the login that has a place loads the scenery, and an open page or the lore never does', () => {
  const place = more => { const html = draw(h('p'), { shell: { ...shell, ...more } }); return [html.match(/data-place="(\w+)"/)[1], html.includes('scene.css'), html.includes('data-calm')] }
  assert.deepEqual(place({ section: '/today' }), ['plain', true, false])
  assert.deepEqual(place({ section: '/stats' }), ['shore', true, true])
  for (const section of ['/lore', '/glossary', '', 'constructor']) assert.deepEqual(place({ section }), ['open', false, true], section)
  assert.deepEqual(place({ audience: 'public', section: '/today' }), ['open', false, true])
  const ui = readFileSync(here('../../gamelab/web/static/ui.css'), 'utf8')
  assert.doesNotMatch(ui, /\/art\//)
})

test('the head of a page: the ways back only where there are any', () => {
  assert.match(draw(h(PageHead, { title: 'One', back: [{ href: '/lines', name: ['Lines'] }] }, h('p', null, 'x'))), /<header class="pagehead"><p class="back">.*<\/p><h1>One<\/h1><p>x<\/p><\/header>/)
  assert.match(draw(h(PageHead, { title: 'One' })), /<header class="pagehead"><h1>One<\/h1><\/header>/)
})

test('each state has a mark and a word of its own', () => {
  const seen = ['ready', 'sweep', 'blocked', 'missing', 'unfinished', 'stale', 'done', 'unresolved', 'closed'].map(state => draw(h(State, { state })).match(/<svg[^>]*>(.*?)<\/svg><span>(.*?)<\/span>/).slice(1))
  assert.deepEqual([new Set(seen.map(s => s[0])).size, new Set(seen.map(s => s[1])).size], [9, 9])
  assert.match(draw(h(State, { state: 'closed', word: 'Closed on 4 Oct' })), /<span>Closed on 4 Oct<\/span>/)
})

test('a tag in the title is shown as text', () => {
  const html = draw(h('p'), { title: 'Archive: <x> & y' })
  assert.match(html, /<title>Archive: &lt;x&gt; &amp; y - Stage browser<\/title>/)
})

test('every page has a fixture and is drawn from it', () => {
  const names = readdirSync(here('../src/pages')).map(f => f.replace('.jsx', '')).sort()
  assert.deepEqual(Object.keys(pages).sort(), names)
  assert.deepEqual(readdirSync(here('fixtures')).map(f => f.replace('.json', '')).sort(), names)
  for (const name of names) {
    const doc = JSON.parse(readFileSync(here(`fixtures/${name}.json`), 'utf8'))
    assert.equal(doc.page, name)
    const html = render(doc)
    assert.ok(html.startsWith('<!DOCTYPE html>\n<html lang="en"') && html.endsWith('</body></html>\n'), name)
    assert.equal(html.match(/<main/g).length, 1, name)
    assert.throws(() => render({ ...doc, props: { ...doc.props, unknown: 1 } }), { message: `${name}: doc.props.unknown is not in the shape` })
  }
})

/** The fixture of a page drawn with other props, without the shell. */
function page(name, change = p => p) {
  const doc = JSON.parse(readFileSync(here(`fixtures/${name}.json`), 'utf8'))
  return render({ ...doc, props: change(doc.props) }).split('</nav>')[1]
}
const DETAILS = '<details class="fold details" data-key="details">'

test('/upgrades: sections in order, one numbered list, commands in Details alone', () => {
  const html = page('Upgrades')
  assert.deepEqual([...html.matchAll(/<section class="sec" id="(\w+)"/g)].map(m => m[1]),
    ['claim', 'now', 'trade', 'whatif', 'wait', 'blocked', 'notcounted', 'holds', 'records'])
  assert.equal(html.match(/<ol/g).length, 1)
  assert.match(html, /<h3>Test Spell<\/h3><p class=\"figure\">Level 3 <b>to<\/b> 5<\/p>.*?<dt>Blue Dust<\/dt><dd>1,200<\/dd>.*?<p>Stop at level 5\.<\/p>/)
  assert.match(html, /id="notcounted"><h2>Rewards not counted<\/h2><p>This part could not be shown\.<\/p>/)
  assert.doesNotMatch(html.split(DETAILS)[0], /tools\.|<code/)
  assert.equal(html.split(DETAILS)[1].match(/<code>/g).length, 2)
  assert.match(html, /<main id="live" data-refresh="30">.*<\/main><script src="\/static\/live\.js" defer=""><\/script>/)
})

test('/upgrades: a plan not to be followed is one closed fold, and a hosted copy has a date and no script', () => {
  const html = page('Upgrades', p => ({ ...p, refresh: { state: 'none', seconds: null }, plan: { ...p.plan, follow: false, days: { left: null, date: [{ text: '10 Jan', at: 86400 }] } } }))
  const [open, fold] = html.split('<details class="fold" data-key="plan">')
  assert.match(open, /No purchase to follow until a new plan is made\./)
  assert.doesNotMatch(open, /<section|Test Spell|href="#/)
  assert.match(fold, /^<summary>The plan as it was made\. Do not buy from it\.<\/summary><section/)
  assert.match(open, /The season ends on <span data-when="age" data-at="86400">10 Jan<\/span>/)
  assert.doesNotMatch(html, /<script|id="live"/)
})

test('the board: a cell stands where it is, a number is an own unit, a letter an enemy, and its words name them all', () => {
  const html = draw(h(Board, { squares: [[0, 0], [0, 1]], units: [{ number: 1, name: 'Ally', cell: [0, 0] }, { number: 2, name: 'No square', cell: null }],
    foes: [{ mark: 'A', name: 'Foe', cell: [0, 1] }] }))
  assert.match(html, /aria-label="The formation: 1 Ally. The enemies: A Foe"/)
  // an odd row is half a hexagon to the right, and a higher row is further up
  assert.match(html, /<g class="mark-taken"><text x="0.000" y="0.270">1</)
  assert.match(html, /<g class="mark-foe"><text x="0.866" y="-1.230">A</)
  assert.equal(html.match(/<polygon/g).length, 4)
  assert.match(draw(h(Board, { squares: [], units: [] })), /No board is saved for this stage\./)
  // with a portrait the mark goes to the corner of the cell; two units that share one show different sides of it
  const pair = draw(h(Board, { squares: [], units: ['l', 'r'].map((half, i) => ({ number: i + 1, name: half, face: '/art/unit/1', half, cell: [i, 0] })) }))
  assert.match(pair, /<circle cx="0.000" cy="0.840"/)
  assert.deepEqual([...pair.matchAll(/<image class="(.)" href="\/art\/unit\/1" x="([-.\d]+)"/g)].map(m => [m[1], m[2]]), [['l', '-0.930'], ['r', '-0.338']])
})

test('a result: the board, the boss and the words of the drawn picture, and the heroes themselves where no square is known', () => {
  const doc = JSON.parse(readFileSync(here('./fixtures/ModeResult.json'), 'utf8'))
  const html = render(doc)
  assert.match(html, /Against <b>Gloomtoad<\/b>/)
  assert.match(html, /Level 245, Test tier, Mixed V/)
  assert.match(html, /<details class="full"[^>]*><summary>Show the picture in full size<\/summary><div><img class="card"/)
  doc.props.teams[0].board = null
  assert.match(render(doc), /<div class="field">.*<ul class="party">/)
})

test('/lines: a place, a next stage and a meter for a line of the owner, a sentence for one that is passed', () => {
  const html = page('Lines')
  assert.match(html, /href="\/stage\/12"[^>]*>.*?Your next stage: 12/)
  assert.match(html, /You have passed every stage of this line\./)
  assert.match(page('Lines', p => ({ ...p, mine: [], others: [] })), /No stage line is stored yet\./)
})

test('/stage/<id>: one card for each team, letters for the enemies, a reason where a team cannot run again', () => {
  const doc = JSON.parse(readFileSync(here('./fixtures/Stage.json'), 'utf8'))
  const page = props => render({ ...doc, shell, props: { ...doc.props, ...props } })
  assert.equal(page({}).match(/<section class="stagecard/g).length, doc.props.cards.length)
  assert.match(page({ again: 'ready' }), /<button[^>]* id="replay"/)
  for (const [again, words] of [['hosted', 'only on the site at home'], ['off', 'switched off'], ['unstored', 'were not kept'], ['differs', 'not sure which']]) {
    const html = page({ again })
    assert.ok(html.includes(words) && !html.includes('id="replay"'), again)
  }
  assert.match(page({ foes: null }), /The enemies of this stage are not known\./)
  assert.match(page({ cards: [], teams: [], again: null, battles: [], state: 'none' }), />No team yet<.*Not searched yet\./)
})

test('/account: five columns, the sorted one marked, every head a link, the checks in Details', () => {
  const html = page('Account')
  const heads = html.match(/<thead>.*?<\/thead>/)[0]
  assert.deepEqual(heads.match(/<th [^>]*aria-sort[^>]*><a [^>]*>[^<]*/g), ['<th scope="col" class="n" aria-sort="descending"><a href="/account?sort=level&amp;desc=0#heroes">Level'])
  assert.equal(heads.match(/<a /g).length, 5)
  const rows = html.match(/<tbody>.*?<\/tbody>/)[0].split('</tr>').map(r => [...r.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map(m => m[1]))
  assert.deepEqual(rows.slice(0, 2), [['<a class="who" href="/hero/1"><span class="face"><img src="/art/unit/1" alt="" loading="lazy"/></span><span>Amber<small> (hired)</small></span></a>', 'Rare+', '102', '21', '1,234K'], ['<span class="who"><span class="face"></span><span>Beryl</span></span>', '2', '101', '20', '-']])
  const [open, details] = html.split(DETAILS)
  assert.doesNotMatch(open, /rule|template|engine|equal|<code/)
  assert.match(details, /under rule 4.*1 of 2 compared heroes.*off by one.*<code>/)
})

test('the lore: headings in order, one switch, no word of ours in one text with a word of the game', () => {
  for (const name of ['LoreList', 'LoreGroup', 'LoreLine', 'LoreTalk', 'LoreCases', 'Glossary']) {
    const levels = [...page(name).matchAll(/<h([1-6])/g)].map(m => Number(m[1]))
    assert.equal(levels.filter(l => l === 1).length, 1, name)
    levels.reduce((before, l) => { assert.ok(l <= before + 1, `${name}: h${before} to h${l}`); return l }, 0)
    assert.doesNotMatch(page(name), /<form|<script/, name)
  }
  const line = page('LoreLine')
  assert.match(line, /<b class="by">Keeper<\/b> Which way\?/)
  assert.match(line, /<span>Shown when it is skipped:<\/span> They spoke of lamps\./)
  assert.match(line, /<ol class="answers"><li><p>Left<\/p><div class="said"><p class="dline" data-row="9102">/)
  assert.match(line, /<a rel="next" href="\/lore\/line\/71\?g=f"><span>Next part<\/span>Chapter 7, part 2<\/a>/)
  assert.doesNotMatch(line, /rel="prev"/)
  assert.match(page('LoreGroup'), /<span>Zone:<\/span> The old mill/)
})

test('the lore: a part with nothing to read is no link and stands in a closed fold', () => {
  const [open, fold] = page('LoreList').split('<details class="fold sec">')
  assert.match(fold, /^<summary>Parts without a text \(2\)<\/summary>/)
  assert.doesNotMatch(fold, /<a /)
  assert.match(open, /<li id="line-70"><a href="\/lore\/line\/70\?g=m">The lost lamp<\/a> <span class="muted">2 steps<\/span><\/li>/)
})

test('the investigation log: a case stands once, and each of its entries keeps its own address', () => {
  const html = page('LoreCases')
  assert.equal(html.match(/<h2>/g).length, 2)
  assert.match(html, /<h2>The lost lamp<\/h2><ul class="rows"><li id="case-1">.*<\/li><li id="case-2">Found again\.<\/li><\/ul>/)
  assert.match(html, /<li id="case-3">/)
})

test('the jump links of a long text stand in a fold, those of a short one before it', () => {
  const steps = n => Array.from({ length: n }, (_, i) => ({ name: `Step ${i}`, texts: [['x']], conversations: [] }))
  const links = n => draw(h(pages.LoreLine.default, { heading: ['One'], back: [{ href: '/lore', name: ['Lore'] }], steps: steps(n) }))
  assert.doesNotMatch(links(24), /<details class="fold/)
  assert.match(links(25), /<details class="fold contents"><summary>On this page \(25\)<\/summary><div class="jumps" role="group" aria-label="On this page">/)
})

test('the glossary: letters that have a word, each to its first word; the rest without a name', () => {
  const html = page('Glossary')
  assert.match(html, /aria-label="On this page"><a href="#k-Amb">A<\/a><a href="#k-Bell">B<\/a><\/div>/)
  assert.match(html, /<img src="\/pic\/Arch" alt="Archer"/)
  const nameless = html.split('Without a name in the game')[1]
  assert.match(nameless, /<li id="k-Rule"><img src="\/pic\/Rule" alt="Picture of this rule"/)
  assert.doesNotMatch(nameless.replace(/<[^>]*>/g, ' '), /Rule|Gone/)
})

test('only astryx.js imports Astryx, and no part takes a handler', () => {
  const files = readdirSync(here('../src'), { recursive: true }).filter(f => /\.(jsx|m?js)$/.test(f))
  const holding = words => files.filter(f => words.test(readFileSync(here(`../src/${f}`), 'utf8')))
  assert.deepEqual(holding(/['"]@astryxdesign\//), ['astryx.js'])
  assert.deepEqual(holding(/\son[A-Z]\w*=/), [])  // React drops a handler when it draws on the server: a dead button
})

test('a hero that is not owned is dim and says so, and one without a portrait has a silhouette', () => {
  const html = page('Heroes')
  assert.match(html, /<li class="away"><span class="bust"><span class="blank"><\/span><\/span><a class="cover" href="\/hero\/9">Cleo<\/a>.*?<span class="own">Not owned<\/span><\/li>/)
  assert.equal(html.match(/class="away"/g).length, 1)
  assert.match(html, /<img src="\/art\/faction\/7" alt="Red &amp; blue"/)  // the mark says the faction to a screen reader
})

test('the guide draws single heroes as a gallery, a pair in a line and a team as a team', () => {
  const html = page('Guide')
  assert.deepEqual(['class="gallery"', 'class="folk"', 'class="team"'].map(x => html.split(x).length - 1), [1, 1, 1])
})

test('the team that won most stands large, and all are rows, ten in sight', () => {
  const team = won => ({ heroes: [{ name: 'Anna', href: '/hero/7', face: null }], won })
  const teams = n => page('Synergy', p => ({ ...p, teams: { stages: 30, rows: Array.from({ length: n }, (_, i) => team(30 - i)) } })).split('id="teams"')[1].split('</section>')[0]
  assert.match(teams(1), /<p class="figure">30<small> stages won, of 30<\/small><\/p><ul class="party">/)
  assert.match(teams(13), /<summary>The rest of this list \(3\)<\/summary>/)
  assert.match(teams(0), /No team won here yet\./)
})

test('Today of a hosted copy: the day of the reader is Play, open and first, the others are closed', () => {
  const DAY = 86400, script = readFileSync(here('../../gamelab/web/static/when.js'), 'utf8')
  const read = today => {  // when.js on two days, in as much of a page as it touches
    const order = [], links = { play: { textContent: '4' }, tomorrow: { textContent: '5' } }, moved = []
    const nav = { prepend: x => moved.push(x) }
    const folds = [['play', 1], ['tomorrow', 2]].map(([id, d]) => ({ id, h: { textContent: `Planned for ${d} Jan` }, open: true,
      getAttribute: () => String(d * DAY), querySelector() { return this.h }, before: x => order.push(x.id) }))
    Object.values(links).forEach(a => { a.parentNode = nav })
    const document = { querySelectorAll: q => q === '[data-day]' ? folds : [], querySelector: q => links[q.match(/#(\w+)/)[1]] }
    new Function('document', 'Date', script)(document, { now: () => today * DAY * 1000 + 5 })
    return [folds.map(f => [f.h.textContent, f.open]), order, moved.map(a => a.textContent)]
  }
  assert.deepEqual(read(1), [[['Play', true], ['Tomorrow, 2 Jan', false]], [], []])
  assert.deepEqual(read(2), [[['Planned for 1 Jan', false], ['Play', true]], ['tomorrow'], ['Play']])
  assert.deepEqual(read(3), [[['Planned for 1 Jan', false], ['Planned for 2 Jan', false]], [], []])
})
