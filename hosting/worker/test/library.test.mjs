// The pinned library under this runtime, before any code of ours: one registration and one sign-in of the software
// authenticator (WEB-15). When this fails, the choice of library is in question, not the gate.
import assert from 'node:assert/strict'
import test from 'node:test'
import * as webauthn from '@simplewebauthn/server'
import { Authenticator, HOST, ORIGIN } from './support.mjs'

for (const alg of ['ES256', 'RS256']) {
  test(`the library verifies a registration and a sign-in with ${alg}`, async () => {
    const device = await Authenticator.make(alg)
    const expected = { expectedOrigin: ORIGIN, expectedRPID: HOST, requireUserVerification: true }
    const create = await webauthn.generateRegistrationOptions({ rpName: 'x', rpID: HOST, userName: 'x' })
    const made = await webauthn.verifyRegistrationResponse({ response: device.create(create), expectedChallenge: create.challenge, ...expected })
    assert.equal(made.verified, true)
    const get = await webauthn.generateAuthenticationOptions({ rpID: HOST })
    const { verified } = await webauthn.verifyAuthenticationResponse({ response: await device.get(get), expectedChallenge: get.challenge,
      credential: made.registrationInfo.credential, ...expected })
    assert.equal(verified, true)
  })
}
