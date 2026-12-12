// Render the README and social card with the same fonts and art as GitHub Pages.
// Start a local server with python3 -m http.server 8752 -d docs --bind 127.0.0.1
// Then run NODE_PATH="$PWD/build/docs/node_modules" node gui/make_social.cjs
// after installing Playwright in build/docs and its Chromium browser.
const path = require('node:path')
const { chromium } = require('playwright')

async function render() {
  const output = file => path.resolve(__dirname, '../docs', file + '.png')
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH})
  try {
    const page = await browser.newPage({viewport: {width: 1280, height: 640}, reducedMotion: 'reduce'})
    await page.goto('http://127.0.0.1:8752/')
    await page.evaluate(() => document.fonts.ready)
    await page.addStyleTag({ content: [
      'body {background:transparent}',
      'body > :not(main), main > :not(.hero), .hero p, .requirements {display:none}',
      '.hero {height:640px;border:0}',
      '.hero .wrap {padding-top:96px}',
      '.brand {font-size:36px;gap:14px}',
      '.brand img {width:72px;margin-left:-7px}',
      'h1 {font-size:82px;margin-block:30px 36px}',
      '.hero .eyebrow {font-size:20px;gap:20px}',
      '.hearts svg {width:28px;height:26px}',
      '.actions {display:none}',
    ].join('\n') })
    await page.evaluate(() => {
      const hero = document.querySelector('.hero .wrap')
      hero.prepend(document.querySelector('header .brand'))
      hero.append(hero.querySelector('.eyebrow'))
    })
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({path: output('og')})
    await page.addStyleTag({content: [
      '.hero {background:transparent;text-align:left}',
      '.hero .wrap {padding:40px 0}',
      '.hero .wrap > :not(.actions), .landscape {display:none}',
      '.actions {display:flex;gap:40px}',
      '.actions .btn {padding:0 40px;min-height:84px;font-size:30px;border:3px solid var(--ink);border-radius:22px;box-shadow:0 6px var(--ink)}',
    ].join('\n') })
    for (const [file, selector] of [['download', '.primary'], ['guide', '.secondary']]) {
      const {x,y,width,height} = await page.locator('.actions ' + selector).boundingBox()
      await page.screenshot({
        path: output(file), omitBackground: true,
        clip: {x: x-8, y: y-4, width: Math.ceil(width)+16, height: height+16}
      })
    }
  } finally { await browser.close() }
}
render().catch(error => { console.error(error); process.exitCode = 1 })
