// Several people and devices at the same time: a page that has been open for a while neither undoes what others changed
// nor misses it. Two pages against the same test server (a copy of the data).
import { expect, test } from '@playwright/test'
import { login, visit } from './helpers.js'

test.describe.configure({ mode: 'serial' })
test.beforeEach(({}, info) => test.skip(info.project.name !== 'desktop', 'one size is enough'))

const vibes = '#/richtungen'
const card = (page, name) => page.locator('.scard .t').getByText(name, { exact: true })
const names = (page) => page.evaluate(async () => (await (await fetch('/api/config')).json()).stile.map((s) => s.name))
/** Change the configuration as another device would: only the change is sent. */
const elsewhere = (page, changes) => page.evaluate(async (body) => (await fetch('/api/config/changes', {
  method: 'PUT', headers: { 'X-Tuttiphon': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).status, { changes })
const vibe = (id, name) => ({ id, name, icon: 'i:music', group: 'Thema', kind: 'normal', genres: [], artists: ['Testband'], albums: [], titles: [] })

test('what another device adds appears and survives the next save here', async ({ browser }) => {
  const [here, there] = [await browser.newContext({ locale: 'de-DE' }), await browser.newContext({ locale: 'de-DE' })]
  await login(here, 'admin')
  await login(there, 'admin')
  const [a, b] = [await here.newPage(), await there.newPage()]
  expect(await visit(a, vibes)).toEqual([])
  expect(await visit(b, vibes)).toEqual([])
  expect(await elsewhere(b, { stile: { items: [{ item: vibe('e2e-one', 'Vom Handy'), after: null }] } })).toBe(200)
  await expect(card(a, 'Vom Handy')).toBeVisible({ timeout: 12000 })   // without reloading
  // a page that hears nothing for a while (asleep, bad network) …
  let last
  await a.route('**/api/task*', async (r) => {
    last ??= await (await r.fetch()).text()
    await r.fulfill({ contentType: 'application/json', body: last })
  })
  await expect.poll(() => !!last).toBe(true)
  expect(await elsewhere(b, { stile: { items: [{ item: vibe('e2e-two', 'Auch vom Handy'), after: null }], deleted: ['e2e-one'] } })).toBe(200)
  // … saves something of its own: the vibe it does not know yet stays, the deleted one does not come back
  a.once('dialog', (d) => d.accept('Vom Rechner'))
  const saved = a.waitForResponse((r) => r.request().method() === 'PUT' && r.url().endsWith('/api/config/changes'))
  await a.getByRole('button', { name: 'Neue Richtung' }).click()
  expect((await saved).status()).toBe(200)
  const now = await names(b)
  expect(now).toEqual(expect.arrayContaining(['Auch vom Handy', 'Vom Rechner']))
  expect(now).not.toContain('Vom Handy')
  // both pages show the same in the end
  await a.unroute('**/api/task*')
  await a.locator('.sheet').getByRole('button', { name: 'Fertig' }).click()
  for (const page of [a, b]) {
    await expect(card(page, 'Auch vom Handy')).toBeVisible({ timeout: 12000 })
    await expect(card(page, 'Vom Rechner')).toBeVisible({ timeout: 12000 })
    await expect(card(page, 'Vom Handy')).toHaveCount(0)
  }
  await elsewhere(b, { stile: { items: [], deleted: ['e2e-two', 'vom-rechner'] } })
  await expect(card(a, 'Vom Rechner')).toHaveCount(0, { timeout: 12000 })
  await here.close()
  await there.close()
})
