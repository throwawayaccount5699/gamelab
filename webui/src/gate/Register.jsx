// Adding a device. Registering gives no session, so success leads to the passkey sign-in. Signing out is here too, because this page
// is served without the database and /auth/device is not.
import { Frame, Notes } from './Frame.jsx'

export default function Register() {
  return <Frame title="Add this device">
    <form id="register">
      <p id="help">The code comes from the computer that publishes this site. It lasts 10 minutes and works once.</p>
      <label htmlFor="code">Code</label>
      <input id="code" name="code" autoComplete="off" autoCapitalize="characters" spellCheck={false} maxLength={32} required autoFocus
        aria-describedby="help error" />
      <button disabled>Register this device</button>
    </form>
    <Notes />
    <div id="done" hidden>
      <button id="login" type="button" disabled>Sign in now</button>
      <p><a className="row" href="/auth/register">Enter another code</a></p>
    </div>
    <p className="end"><button id="logout" className="quiet" type="button" disabled>Sign out on this device</button></p>
  </Frame>
}
