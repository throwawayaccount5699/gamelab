// Signing out. The Worker sends this page with a session only.
import { Frame, Notes } from './Frame.jsx'

export default function Device() {
  return <Frame title="This device">
    <div id="signed">
      <p><a className="row" href="/">Back to Home</a></p>
      <p>This device is signed in. A sign-in lasts at most 30 days.</p>
      <button id="logout" type="button" disabled>Sign out</button>
    </div>
    <Notes />
    <div id="done" hidden>
      <p><a className="row" href="/">Sign in</a></p>
      <p><a className="row" href="/lore">Lore</a></p>
    </div>
    <h2>Add or remove a device</h2>
    <p>To add one, open this site on it and choose "New device? Enter a code". The computer that publishes this site makes the code,
      with <code>tools.web gate invite</code>.</p>
    <p>To remove one, use <code>tools.web gate list</code> and <code>gate remove</code> on that computer. It is signed out within a minute.</p>
  </Frame>
}
