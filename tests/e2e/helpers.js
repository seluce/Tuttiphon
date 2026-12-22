// Shared test helpers: open a page signed in as admin or user and collect errors.
import { readFileSync } from 'node:fs'
import { expect } from '@playwright/test'
import { STATE } from './setup.js'

export const state = () => JSON.parse(readFileSync(STATE, 'utf8'))

/** Sign in as a role; the tour and the welcome assistant count as already seen. */
export async function login(context, role) {
  await context.addCookies([{ name: 'tuttiphon', value: state()[role], url: 'http://127.0.0.1:8790' }])
  await context.addInitScript((u) => {
    localStorage.setItem(`tuttiphon-tour:${u}`, '1')
    localStorage.setItem(`tuttiphon-welcome:${u}`, '1')
  }, state()[`${role}Account`] || '')
}

/** Close the open sheet with Esc and wait until it is gone. Closing goes one step back in the history – opening another page
 *  or reloading meanwhile would be undone or aborted. */
export async function escape(page) {
  await page.keyboard.press('Escape')
  await expect(page.locator('.sheet')).toHaveCount(0)
  await page.waitForFunction(() => !history.state?.ntSheet)
}

/** Open a page, wait until it has settled, and make sure there were no JavaScript or console errors. */
export async function visit(page, hash) {
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => { if (m.type() === 'error' && !/service ?worker|sw\.js|Failed to load resource/i.test(m.text())) errors.push(m.text()) })
  await page.goto('/' + hash)
  await expect(page.locator('main')).not.toContainText('Tuttiphon startet')
  await page.waitForLoadState('networkidle')
  await expect(page.locator('main')).not.toBeEmpty()
  return errors
}
