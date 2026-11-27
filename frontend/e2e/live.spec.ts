import { expect, test } from '@playwright/test'

test('checks every workspace page with provider data', async ({ page, request }) => {
  test.skip(process.env.E2E_LIVE !== '1', 'Requires the explicitly enabled live pipeline')
  const analyticsResponse = await request.get('/api/analytics?dataset=real')
  expect(analyticsResponse.ok()).toBe(true)
  const analytics = await analyticsResponse.json()
  expect(analytics.sample).toBeGreaterThan(0)
  expect(analytics.sources.some((source: string) => ['remotive', 'arbeitnow'].includes(source))).toBe(true)
  expect(analytics.synthetic).toBe(false)

  const jobs = await (await request.get('/api/vacancies?dataset=real')).json()
  const applications = await (await request.get('/api/applications?dataset=real')).json()
  const candidate = jobs.items.find((job: { id: number; source: string }) =>
    ['remotive', 'arbeitnow'].includes(job.source) &&
    !applications.some((application: { vacancy_id: number }) => application.vacancy_id === job.id))
  expect(candidate).toBeDefined()
  const plan = await request.put('/api/applications/' + candidate.id + '/plan')
  expect(plan.ok()).toBe(true)
  try {
    await page.goto('/')
    await page.getByRole('combobox', { name: 'Dataset' }).selectOption('real')
    await expect(page.getByRole('img', { name: 'Publication activity' })).toBeVisible()
    await expect(page.getByText('Synthetic demo data')).toHaveCount(0)
    const cases = [
      ['vacancies', 'Publication date'], ['market', 'Data completeness'], ['gap', 'Already above threshold'],
      ['profile', 'Desired salary'], ['applications', candidate.title], ['notifications', 'Alert subscriptions'],
      ['health', 'Last success'], ['settings', 'Source updates'],
    ]
    for (const [route, label] of cases) {
      await page.goto('/#' + route)
      await expect(page.getByText(label, { exact: true }).first()).toBeVisible()
      await expect(page.getByText('Unable to load data')).toHaveCount(0)
    }
    await page.goto('/#salary')
    const salary = await (await request.get('/api/analytics?dataset=real')).json()
    await expect(page.getByText(salary.salary.length > 0 ? 'Median' : 'No results for this view.', { exact: true }).first()).toBeVisible()
  } finally {
    await request.delete('/api/applications/' + candidate.id)
  }
})
