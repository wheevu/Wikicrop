const { defineConfig } = require('@playwright/test');
const os = require('node:os');
const path = require('node:path');

module.exports = defineConfig({
  testDir: __dirname,
  testMatch: '*.spec.cjs',
  workers: 1,
  retries: 0,
  reporter: 'list',
  outputDir: process.env.RICE_READER_ARTIFACTS || path.join(os.tmpdir(), 'opencode', 'rice-reader-browser-review', `run-${process.pid}-${Date.now()}`),
  use: {browserName: 'chromium', channel: 'chrome', trace: 'retain-on-failure', screenshot: 'only-on-failure'}
});
