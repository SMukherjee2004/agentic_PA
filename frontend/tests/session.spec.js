import { test as base, expect } from '@playwright/test'
import { createServer } from 'vite'

const test = base.extend({
  baseURL: async ({}, use) => {
    const server = await createServer({
      server: { host: '127.0.0.1', port: 0 },
      define: { 'import.meta.env.VITE_BACKEND_URL': JSON.stringify('/api') },
    })
    try {
      await server.listen()
      await use('http://127.0.0.1:' + server.httpServer.address().port)
    } finally {
      await server.close()
    }
  },
})

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/me', route => route.fulfill({ json: {email:'test@example.com'} }))
  await page.route('**/api/rag/status', route => route.fulfill({ json: {status:'idle'} }))
})

test('reviews arguments, confirms, and clears private content on logout', async ({ page }) => {
  let submissions = 0
  await page.route('**/api/chat', route => route.fulfill({json: {
    reply:'Review this email', tools_called:[{tool:'send_email', args:{to:'recipient@example.com'},
      action_id:'one', result:'Pending'}],
  }}))
  await page.route('**/api/actions/one/confirm', route => {
    submissions++
    return route.fulfill({json:{result:'Message sent'}})
  })
  await page.route('**/api/auth/logout', route => route.fulfill({json:{signed_out:true}}))
  await page.goto('/')
  await page.locator('#chat-input').fill('Private draft')
  await page.locator('#send-btn').click()
  await expect(page.getByText(/recipient@example.com/)).toBeVisible()
  expect(submissions).toBe(0)
  await page.getByRole('button', {name:'Confirm action'}).click()
  await expect(page.getByText('Message sent')).toBeVisible()
  await page.locator('#chat-input').fill('Unsent confidential text')
  await page.getByRole('button', {name:'Sign Out'}).click()
  await expect(page.getByText('Private draft')).toHaveCount(0)
  await expect(page.getByText('Message sent')).toHaveCount(0)
  await expect(page.locator('#chat-input')).toHaveValue('')
  expect(submissions).toBe(1)
})

test('restores active sync and handles expiry during polling', async ({page}) => {
  let polls = 0
  await page.route('**/api/rag/status', route => {
    polls++
    if (polls < 3) return route.fulfill({json:{status:'indexing'}})
    return route.fulfill({status:401, json:{detail:'Session expired'}})
  })
  await page.goto('/')
  await expect(page.locator('#sync-btn')).toBeDisabled()
  await expect(page.getByRole('alert')).toHaveText('Session expired')
  await expect(page.locator('#login-btn')).toBeVisible()
})



test('a chat finishing after sign-out stays off screen', async ({page}) => {
  let entered
  const started = new Promise(resolve => { entered = resolve })
  let finish
  const release = new Promise(resolve => { finish = resolve })
  await page.route('**/api/chat', async route => {
    entered()
    await release
    await route.fulfill({json:{reply:'Late private reply', tools_called:[]}})
  })
  await page.route('**/api/auth/logout', route => route.fulfill({json:{signed_out:true}}))
  await page.goto('/')
  await page.locator('#chat-input').fill('Private question')
  await page.locator('#send-btn').click()
  await started
  await page.locator('#logout-btn').click()
  await expect(page.locator('#login-btn')).toBeVisible()
  const delivered = page.waitForResponse('**/api/chat')
  finish()
  await delivered
  await expect(page.getByText('Private question')).toHaveCount(0)
  await expect(page.getByText('Late private reply')).toHaveCount(0)
})
