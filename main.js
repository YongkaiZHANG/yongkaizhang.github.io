const root = document.documentElement;
const shell = document.querySelector('.shell');
const themeButton = document.querySelector('.theme-switch');
const collapseButton = document.querySelector('.collapse');
const navLinks = [...document.querySelectorAll('.sidebar nav a')];
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');

function updateThemeLabel() {
  const next = root.dataset.theme === 'light' ? 'Dark' : 'Light';
  themeButton.querySelector('.theme-label').textContent = next + ' mode';
  const label = 'Switch to ' + next.toLowerCase() + ' mode';
  themeButton.setAttribute('aria-label', label);
  themeButton.title = label;
  document.querySelector('meta[name="theme-color"]').content =
    root.dataset.theme === 'light' ? '#eff4f8' : '#101c29';
}

function setTheme(theme) {
  root.dataset.theme = theme;
  try {
    localStorage.setItem('portfolio-theme', theme);
  } catch {
    // The theme still works if browser storage is disabled.
  }
  updateThemeLabel();
}

let themeTransition;
themeButton.addEventListener('click', () => {
  if (themeTransition) return;
  const theme = root.dataset.theme === 'light' ? 'dark' : 'light';
  if (!document.startViewTransition || reducedMotion.matches) {
    setTheme(theme);
    return;
  }
  const rect = themeButton.getBoundingClientRect();
  const x = rect.x + rect.width / 2;
  const y = rect.y + rect.height / 2;
  const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  themeTransition = document.startViewTransition(() => setTheme(theme));
  themeTransition.ready.then(() => {
    root.animate(
      { clipPath: ['circle(0px at ' + x + 'px ' + y + 'px)', 'circle(' + radius + 'px at ' + x + 'px ' + y + 'px)'] },
      { duration: 450, easing: 'ease-out', pseudoElement: '::view-transition-new(root)' }
    );
  }).catch(() => {});
  themeTransition.finished.then(() => { themeTransition = undefined; }, () => { themeTransition = undefined; });
});
updateThemeLabel();

const mobileNav = matchMedia('(max-width: 700px)');
const sidebar = collapseButton.closest('.sidebar');
let menuOpen = false;

function syncNavigation() {
  const expanded = mobileNav.matches ? menuOpen : !shell.classList.contains('compact');
  const label = mobileNav.matches
    ? (expanded ? 'Close navigation' : 'Open navigation')
    : (expanded ? 'Collapse sidebar' : 'Expand sidebar');
  collapseButton.setAttribute('aria-expanded', String(expanded));
  collapseButton.setAttribute('aria-label', label);
  collapseButton.title = label;
}

function closeMenu() {
  menuOpen = false;
  syncNavigation();
}

collapseButton.addEventListener('click', () => {
  if (mobileNav.matches) menuOpen = !menuOpen;
  else shell.classList.toggle('compact');
  syncNavigation();
});
mobileNav.addEventListener('change', closeMenu);
document.addEventListener('click', event => {
  if (!menuOpen) return;
  const navLink = event.target.closest('.sidebar nav a[href^="#"]');
  if (navLink) {
    const section = document.getElementById(navLink.getAttribute('href').slice(1));
    closeMenu();
    if (!section) return;
    const target = section.querySelector('h1, h2') || section;
    if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
    requestAnimationFrame(() => target.focus({ preventScroll: true }));
    return;
  }
  if (!sidebar.contains(event.target) || event.target.closest('a')) closeMenu();
});
document.addEventListener('keydown', event => {
  if (menuOpen && event.key === 'Escape') {
    closeMenu();
    collapseButton.focus();
  }
});
syncNavigation();
sidebar.classList.add('menu-ready');

// On phones, keep the name out of the sticky bar while the real title is on screen.
const heroTitle = document.querySelector('#home .ts-title');
if (heroTitle) {
  const syncTitle = visible => shell.classList.toggle('title-visible', visible);
  const titleInView = () => {
    const rect = heroTitle.getBoundingClientRect();
    return rect.bottom > 0 && rect.top < innerHeight;
  };
  syncTitle(titleInView());
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(entries => {
      syncTitle(entries[entries.length - 1].isIntersecting);
    }, { threshold: 0 }).observe(heroTitle);
  } else {
    addEventListener('scroll', () => syncTitle(titleInView()), { passive: true });
  }
}

// Keep the project studies together without adding history entries while scrolling.
if (document.getElementById('home')) {
  const sectionNav = {
    home: '#home',
    projects: '#projects',
    'hybrid-bonding': '#projects',
    'layout-automation': '#projects',
    'power-delivery': '#projects',
    tools: '#tools',
    'research-notes': 'notes.html',
    about: 'about.html'
  };
  const sections = Object.keys(sectionNav)
    .map(id => document.getElementById(id))
    .filter(Boolean);
  const lastSection = sections[sections.length - 1];
  let current = navLinks.find(link => link.hasAttribute('aria-current')) || null;
  function highlightSection() {
    const marker = Math.max(100, innerHeight * .25);
    const atBottom = scrollY > 0 && Math.ceil(scrollY + innerHeight) >= document.documentElement.scrollHeight - 2;
    const section = atBottom
      ? lastSection
      : sections.filter(item => item.getBoundingClientRect().top <= marker).pop() || sections[0];
    const active = navLinks.find(link => link.getAttribute('href') === sectionNav[section.id]) || null;
    if (active === current) return;
    for (const link of navLinks) {
      if (link === active) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
    current = active;
  }
  addEventListener('scroll', highlightSection, { passive: true });
  addEventListener('resize', highlightSection);
  addEventListener('pageshow', highlightSection);
  highlightSection();
}

const artworks = {
  pixels(ctx) {
    for (let row = 0; row < 7; row++) {
      for (let col = 0; col < 12; col++) {
        const x = 26 + col * 26;
        const y = 16 + row * 22;
        ctx.fillStyle = ['#60c8c0', '#3c879f', '#28708b', '#25536c'][(col * 5 + row * 3) % 4];
        if (row === 3 || col === 6) ctx.fillStyle = '#ffc08b';
        rectangle(ctx, x, y, 18, 14, 3, true);
        ctx.fillStyle = '#fff2db36';
        ctx.fillRect(x + 3, y + 3, 5, 2);
      }
    }
    ctx.strokeStyle = '#ffd8ae';
    ctx.lineWidth = 1.6;
    rectangle(ctx, 178, 53, 26, 22, 4);
  },
  floorplan(ctx) {
    ctx.strokeStyle = '#afe1d6';
    ctx.lineWidth = 1.25;
    rectangle(ctx, 45, 19, 270, 132, 7);
    ctx.strokeStyle = '#91bfb487';
    ctx.setLineDash([3, 4]);
    rectangle(ctx, 51, 25, 258, 120, 4);
    ctx.setLineDash([]);
    const modules = [
      [187, 39, 75, 38, '#536d69', 'ARRAY'],
      [112, 88, 147, 42, '#395d57', 'ANALOG'],
      [66, 89, 36, 40, '#465960', 'I/O'],
      [272, 42, 23, 88, '#526963', ''],
      [66, 40, 111, 36, '#55756b', 'CONTROL']
    ];
    ctx.font = '600 8px monospace';
    for (const [x, y, w, h, color, label] of modules) {
      ctx.fillStyle = color;
      rectangle(ctx, x, y, w, h, 3, true);
      ctx.strokeStyle = '#b7eee07a';
      rectangle(ctx, x, y, w, h, 3);
      ctx.fillStyle = '#d5efdf';
      ctx.fillText(label, x + 7, y + 15);
    }
  },
  skills(ctx) {
    ctx.fillStyle = '#14243a';
    ctx.strokeStyle = '#85bce580';
    rectangle(ctx, 57, 14, 246, 145, 8, true);
    rectangle(ctx, 57, 14, 246, 145, 8);
    ctx.fillStyle = '#243b58';
    ctx.fillRect(58, 38, 244, 1);
    ctx.font = '600 9px monospace';
    ctx.fillStyle = '#bcdaf2';
    ctx.fillText('layout.il', 75, 30);
    ctx.font = '10px monospace';
    const lines = [
      ['procedure(drawArray(rows cols)', '#83dce4'],
      ['  for(row 0 rows-1', '#e7ca92'],
      ['    for(col 0 cols-1', '#e7ca92'],
      ['      placePixel(row col)', '#b6cfb1'],
      ['    )', '#ddd1dc'],
      ['  )', '#ddd1dc'],
      [')', '#ddd1dc']
    ];
    lines.forEach(([line, color], index) => {
      const y = 55 + index * 14;
      ctx.fillStyle = '#c0a3b9';
      ctx.fillText(String(index + 1), 73, y);
      ctx.fillStyle = color;
      ctx.fillText(line, 97, y);
    });
  }
};

function rectangle(ctx, x, y, width, height, radius, fill = false) {
  ctx.beginPath();
  ctx.roundRect(x, y, width, height, radius);
  if (fill) ctx.fill();
  else ctx.stroke();
}

function drawArtwork(canvas) {
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const density = Math.min(devicePixelRatio, 2);
  canvas.width = Math.round(width * density);
  canvas.height = Math.round(height * density);
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.scale(density, density);
  const kind = canvas.dataset.art;
  const palette = {
    pixels: ['#174960', '#0c2338', '#a5d8ff20'],
    floorplan: ['#1a4c55', '#0f2931', '#c5eadd24'],
    skills: ['#304463', '#151f32', '#e7abcf22']
  }[kind];
  const background = ctx.createLinearGradient(0, 0, width, height);
  background.addColorStop(0, palette[0]);
  background.addColorStop(1, palette[1]);
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = palette[2];
  ctx.lineWidth = .65;
  ctx.beginPath();
  for (let x = 0; x < width; x += 16) {
    ctx.moveTo(x, 0);
    ctx.lineTo(x, height);
  }
  for (let y = 0; y < height; y += 16) {
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
  }
  ctx.stroke();

  const scale = Math.min(width / 360, height / 170);
  ctx.translate((width - 360 * scale) / 2, (height - 170 * scale) / 2);
  ctx.scale(scale, scale);
  artworks[kind](ctx);
}

const observer = new ResizeObserver(entries => {
  for (const entry of entries) drawArtwork(entry.target);
});
for (const canvas of document.querySelectorAll('canvas[data-art]')) observer.observe(canvas);
