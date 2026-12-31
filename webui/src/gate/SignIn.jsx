// The answer to every closed address without a session, so its words must be true for a private page and for one that does not exist.
import { Frame, Notes } from './Frame.jsx'

export default function SignIn() {
  return <Frame title="Sign in">
    <p>This page is private or does not exist.</p>
    <button id="login" type="button" disabled>Sign in with a passkey</button>
    <Notes />
    <p><a className="row" href="/auth/register">New device? Enter a code</a></p>
    <p className="end">Open to everyone: <a href="/lore">Lore</a> and <a href="/glossary">Glossary</a>.</p>
    <p>Access is by invitation.</p>
  </Frame>
}
