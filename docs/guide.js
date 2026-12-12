const toggle = document.querySelector('.toggle')
const menu = document.getElementById('navigation')
toggle.hidden = false
function closeMenu() {
  toggle.setAttribute('aria-expanded', 'false')
}
toggle.addEventListener('click', () => {
  toggle.setAttribute('aria-expanded', String(toggle.getAttribute('aria-expanded') !== 'true'))
})
document.addEventListener('click', event => {
  if (!toggle.contains(event.target)) closeMenu()
})
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && toggle.getAttribute('aria-expanded') === 'true') {
    closeMenu()
    toggle.focus()
  }
})
menu.addEventListener('focusout', event => {
  if (!menu.contains(event.relatedTarget) && !toggle.contains(event.relatedTarget)) closeMenu()
})

function showAnswer() {
  const section = document.getElementById(location.hash.slice(1))
  if (section instanceof HTMLDetailsElement) section.open = true
}
window.addEventListener('hashchange', showAnswer)
showAnswer()

const slides = [
  {
    title: 'Choose your game folder',
    body: 'Open the .dmg and drag Mac Game Porter into Applications. Launch it, click Choose Folder… and select the folder with your game’s .exe and data files.',
    file: 'screenshot.png',
    alt: 'The start screen with Choose Folder in the blue banner.'
  },
  {
    title: 'Check the name and icon',
    body: 'Here’s an example with PES 2018. Keep the automatic icon or click Choose Image… for your own. Click Port Game and stay online while the first setup finishes.',
    file: 'setup.png',
    alt: 'The setup screen with Game name, Choose Image, More Options and Port Game.'
  },
  {
    title: 'Press Play',
    body: 'Your game is also in the Games folder on your Mac. To map a controller, quit the game and open Tools → Settings.exe if your game includes it. Save and close settings before playing.',
    file: 'ready.png',
    alt: 'Example game in Your games with the Tools menu and Play button.'
  }
]
const dialog = document.querySelector('dialog')
const back = document.getElementById('back')
const next = document.getElementById('next')
const preview = document.getElementById('preview')
let current = 0
function showStep(index) {
  current = index
  const slide = slides[index]
  document.getElementById('counter').textContent = 'Step ' + (index + 1) + ' of ' + slides.length
  document.getElementById('guide-title').textContent = slide.title
  document.getElementById('instruction').textContent = slide.body
  preview.src = slide.file
  preview.alt = slide.alt
  back.disabled = index === 0
  next.textContent = index === slides.length - 1 ? 'Done' : 'Next →'
  dialog.scrollTop = 0
}
if (typeof dialog.showModal === 'function') {
  document.querySelectorAll('[data-guide]').forEach(link => {
    link.addEventListener('click', event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
      event.preventDefault()
      showStep(Number(link.dataset.guide))
      dialog.showModal()
    })
  })
  document.getElementById('close').addEventListener('click', () => dialog.close())
  next.addEventListener('click', () => {
    if (current === slides.length - 1) dialog.close()
    else showStep(current + 1)
  })
  back.addEventListener('click', () => {
    showStep(current - 1)
    if (back.disabled) next.focus()
  })
}
