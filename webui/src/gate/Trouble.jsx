// The answer of the Worker when the database or the store fails. It has no script and says nothing of what was asked for.
import { Frame } from './Frame.jsx'

export default function Trouble() {
  return <Frame title="The site is not answering" script={false}>
    <p>This page could not be loaded. Load it again in a minute.</p>
    <p><a className="row" href="/">Go to the start page</a></p>
  </Frame>
}
