// Notifications on this device keep working by themselves: lost subscriptions are registered again at the next start –
// only for the account that turned them on here, and not after signing out. The push service of the browser and the
// answers of the server are played (nothing is registered anywhere).
import { expect, test } from '@playwright/test'
import { login, state, visit } from './helpers.js'

const KEY = 'B' + 'A'.repeat(86)   // 65 bytes, as the browser wants it

/** noted: account the device was turned on for · sub: has the browser a subscription? · known: does the server know it? */
async function device(context, page, { noted, sub, known, subKey = KEY }) {
  await context.addInitScript(({ noted, sub, subKey }) => {
    if (noted && !sessionStorage.getItem('e2e-noted')) localStorage.setItem('tuttiphon-push', noted)
    sessionStorage.setItem('e2e-noted', '1')
    const bytes = (b64) => Uint8Array.from(atob(b64 + '='), (c) => c.charCodeAt(0)).buffer
    const make = (n, key) => ({ endpoint: `https://push.example/${n}`, options: { applicationServerKey: key },
      toJSON: () => ({ endpoint: `https://push.example/${n}`, keys: {} }), unsubscribe: async () => { window.ended = true; now = null; return true } })
    let now = sub ? make('old', bytes(subKey)) : null
    Object.defineProperty(Notification, 'permission', { get: () => 'granted' })
    PushManager.prototype.getSubscription = async () => now
    PushManager.prototype.subscribe = async (o) => {
      if (now && new Uint8Array(now.options.applicationServerKey)[1] !== o.applicationServerKey[1]) throw new DOMException('other key', 'InvalidStateError')
      return (now ??= make('new', o.applicationServerKey.buffer))
    }
  }, { noted, sub, subKey })
  const calls = []
  await page.route('**/api/push/*', (r) => {
    const what = new URL(r.request().url()).pathname.split('/').pop()
    if (what !== 'key' && what !== 'status') calls.push([what, r.request().postDataJSON()?.subscription?.endpoint ?? r.request().postDataJSON()?.endpoint])
    return r.fulfill({ json: { key: { available: true, key: KEY, enabled: true }, status: { known, devices: known ? 1 : 0, key: KEY } }[what] ?? { ok: true } })
  })
  return calls
}

test.beforeEach(async ({ context }, info) => {
  test.skip(info.project.name !== 'desktop', 'one size is enough')
  await login(context, 'user')
})

test('the server lost the device: registered again', async ({ context, page }) => {
  const calls = await device(context, page, { noted: state().userAccount, sub: true, known: false })
  expect(await visit(page, '#/')).toEqual([])
  await expect.poll(() => calls).toEqual([['subscribe', 'https://push.example/old']])
})

test('the browser lost the subscription: a new one', async ({ context, page }) => {
  const calls = await device(context, page, { noted: state().userAccount, sub: false, known: false })
  await visit(page, '#/')
  await expect.poll(() => calls).toEqual([['subscribe', 'https://push.example/new']])
})

test('the server has a new sender key: subscribed anew', async ({ context, page }) => {
  const calls = await device(context, page, { noted: state().userAccount, sub: true, known: true, subKey: 'BB' + 'A'.repeat(85) })
  await visit(page, '#/')
  await expect.poll(() => calls).toEqual([['subscribe', 'https://push.example/new']])
})

test('all is well, turned on for someone else, or never turned on: nothing happens', async ({ browser }) => {
  test.slow()   // three pages, each opened in a context of its own
  for (const how of [{ noted: null, sub: true, known: true }, { noted: 'someone', sub: true, known: false }, { noted: null, sub: false, known: false }]) {
    const context = await browser.newContext({ locale: 'de-DE' })
    await login(context, 'user')
    const page = await context.newPage()
    const calls = await device(context, page, how)
    const asked = page.waitForResponse((r) => r.url().endsWith('/api/push/status'))
    await visit(page, '#/')
    await asked
    await page.waitForTimeout(500)
    expect(calls).toEqual([])
    expect(await page.evaluate(() => localStorage.getItem('tuttiphon-push'))).toBe(how.known ? state().userAccount : how.noted)
    await context.close()
  }
})

test('signing out ends the notifications on this device', async ({ context, page }) => {
  const calls = await device(context, page, { noted: state().userAccount, sub: true, known: true })
  await page.route('**/api/logout', (r) => r.fulfill({ json: { ok: true } }))   // the session is needed by other tests
  await visit(page, '#/einstellungen/konto')
  await page.getByRole('main').getByRole('button', { name: 'Abmelden' }).click()
  await expect.poll(() => calls).toEqual([['unsubscribe', 'https://push.example/old']])
})
