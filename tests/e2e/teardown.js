// Stop the test server (PID via the port – never pkill -f) and delete the data copy. Playwright calls this even when
// setup.js failed: if it started no server, whatever is on the port belongs to someone else (say, another test run).
import { execSync } from 'node:child_process'
import { rmSync } from 'node:fs'
import { PORT, STATE } from './setup.js'

export default async function teardown() {
  const work = process.env.TUTTIPHON_E2E_WORK
  if (!work) return
  const pid = execSync(`ss -ltnp | grep ':${PORT} ' || true`, { encoding: 'utf8' }).match(/pid=(\d+)/)?.[1]
  if (pid) process.kill(Number(pid))
  rmSync(work, { recursive: true, force: true, maxRetries: 10 })   // the server may still be saving
  rmSync(STATE, { force: true })
}
