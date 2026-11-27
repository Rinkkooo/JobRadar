import { expect, test } from '@playwright/test'

test('demo dashboard, filters and personal workflow use the real API', async ({ page, request }) => {
  expect((await request.get('/api/ready')).ok()).toBe(true)
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  await expect(page.getByText('Synthetic demo data')).toBeVisible()
  await expect(page.getByRole('img', { name: 'Publication activity' })).toHaveCount(1)
  await page.getByRole('combobox', { name: 'Role', exact: true }).selectOption('Data Engineer')
  await expect(page.getByRole('heading', { name: 'In-demand skills' })).toBeVisible()
  await page.getByRole('link', { name: 'Vacancies', exact: true }).click()
  await page.getByLabel('Search title or employer').fill('Data Engineer')
  const firstPosting = page.getByRole('row').nth(1)
  await expect(firstPosting).toContainText('Data Engineer')
  const favorite = firstPosting.getByRole('button', { name: /favorite/i })
  if ((await favorite.getAttribute('aria-pressed')) !== 'true') {
    await favorite.click()
    await expect(favorite).toHaveAttribute('aria-pressed', 'true')
  }
  await firstPosting.getByRole('button', { name: 'Match', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('Known weight')
  await page.keyboard.press('Escape')
  await firstPosting.getByRole('button', { name: 'Track', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('Saved')
  await page.getByRole('link', { name: 'Application tracker' }).click()
  await expect(page.getByRole('heading', { name: /Data Engineer/ }).first()).toBeVisible()
  await page.getByRole('textbox', { name: 'Notes', exact: true }).first().fill('Playwright integration')
  await page.getByRole('button', { name: 'Save', exact: true }).first().click()
  await expect(page.getByRole('status')).toContainText('Saved')
  await page.reload()
  await expect(page.getByRole('textbox', { name: 'Notes', exact: true }).first()).toHaveValue('Playwright integration')
  await page.getByRole('button', { name: 'Change language' }).click()
  await expect(page.getByRole('heading', { name: 'Трекер откликов' })).toBeVisible()
  await page.getByRole('button', { name: 'Сменить тему' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  expect(errors).toEqual([])
})

test('analytics and system views render on a narrow viewport', async ({ page, request }) => {
  const config = await (await request.get('/api/settings')).json()
  await page.setViewportSize({ width: 420, height: 900 })
  await page.goto('/#settings')
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()
  const local = page.getByRole('checkbox', { name: 'Local', exact: true })
  const wasEnabled = await local.isChecked()
  try {
    await local.click()
    await expect.poll(async () => {
      const updated = await (await request.get('/api/settings')).json()
      return updated.sources.find((item: { name: string }) => item.name === 'local').enabled
    }).toBe(!wasEnabled)
  } finally {
    await request.put('/api/settings/sources/local', { data: { enabled: wasEnabled } })
  }
  if (config.analytics_engines.includes('clickhouse')) {
    await page.getByRole('combobox', { name: 'Analytics engine' }).selectOption('clickhouse')
  }
  await page.getByRole('button', { name: 'Menu', exact: true }).click()
  await page.getByRole('link', { name: 'Salary analytics' }).click()
  await expect(page.getByRole('columnheader', { name: 'Median', exact: true })).toBeVisible()
  await expect(page.getByText(/Analytics engine (ClickHouse|PostgreSQL)/)).toContainText(
    config.analytics_engines.includes('clickhouse') ? 'ClickHouse' : 'PostgreSQL',
  )
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(420)
  for (const [path, text] of [
    ['market', 'Data completeness'], ['gap', 'Already above threshold'],
    ['profile', 'Desired salary'], ['notifications', 'Alert subscriptions'], ['health', 'Received'],
  ]) {
    await page.goto('/#' + path)
    await expect(page.getByText(text, { exact: true }).first()).toBeVisible()
  }
})
