// What the three pages of the gate share. They are fixed texts: the Worker sends the same bytes to everyone, so nothing of a request
// may come in here. The buttons are off until the Worker's script has run, so a code can never go into the address bar.

export function Frame({ title, script = true, children }) {
  return <html lang="en">
    <head>
      <meta charSet="utf-8" />
      <meta name="viewport" content="width=device-width, initial-scale=1" />
      <title>{`${title} - Stage browser`}</title>
      <link rel="stylesheet" href="/auth/sign.css" />
      {script && <script src="/auth/sign.js" defer />}
    </head>
    <body><main><h1>{title}</h1>{children}</main></body>
  </html>
}

/** What is going on, and what went wrong. The first text stands there until the script runs. */
export function Notes() {
  return <>
    <p id="note" role="status">The buttons on this page need its script, which has not run. Turn on JavaScript or load the page again.</p>
    <p id="error" role="alert" />
  </>
}
