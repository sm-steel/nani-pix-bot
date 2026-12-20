const artbook = document.querySelector<HTMLElement>('#artbook')!;
const find = <T extends HTMLElement = HTMLElement>(selector: string) => artbook.querySelector<T>(selector)!;
const category = find<HTMLSelectElement>('#category');
const search = find<HTMLInputElement>('#search');
const motion = find('#motion');
const all = find('#all');
const viewer = find<HTMLDialogElement>('dialog');
const screen = find('#screen');
const groups = [...artbook.querySelectorAll<HTMLElement>('[data-group]')];
const cards = groups.map(group => [...group.querySelectorAll('article')].map(card => {
  const title = card.querySelector('footer button')!.textContent!;
  const link = card.querySelector('a')!;
  const video = card.querySelector('video');
  const terms = [title, card.dataset.detail, group.dataset.group, card.dataset.section, link.pathname].join(' ').toLowerCase();
  card.querySelectorAll('button').forEach(button => button.onclick = () => openAt(selection.findIndex(item => item.card === card)));
  return { card, title, video, terms, link };
}));
let selection = cards.flat();
let index = 0;

artbook.addEventListener('play', event => {
  for (const clip of artbook.querySelectorAll('video')) {
    if (clip !== event.target) clip.pause();
  }
}, true);

function openAt(position: number) {
  index = (position + selection.length) % selection.length;
  const { card, title, video, link } = selection[index];
  artbook.querySelectorAll('video').forEach(clip => clip.pause());
  const display = video ? video.cloneNode(true) as HTMLVideoElement : new Image();
  if (display instanceof HTMLVideoElement) {
    display.muted = true;
    display.autoplay = true;
  } else {
    display.alt = title;
    display.src = link.href;
  }
  screen.replaceChildren(display);
  find('#caption small').textContent = `${card.dataset.section} · ${index + 1} / ${selection.length}`;
  find('#title').textContent = title;
  find('#caption div').textContent = card.dataset.detail ?? '';
  find<HTMLAnchorElement>('dialog a').href = link.href;
  if (!viewer.open) viewer.showModal();
}

function filter(animations: boolean) {
  motion.ariaPressed = String(animations);
  all.ariaPressed = String(!animations && !category.value);
  const query = search.value.trim().toLowerCase();
  selection = cards.flatMap((items, i) => {
    const group = groups[i];
    const matches = items.filter(({ card, video, terms }) => {
      card.hidden = !terms.includes(query) || (animations ? !video : !!category.value && category.value !== group.dataset.group);
      if (card.hidden) video?.pause();
      return !card.hidden;
    });
    group.hidden = !matches.length;
    group.querySelector('span')!.textContent = String(matches.length);
    return matches;
  });
  find('#count').textContent = String(selection.length);
  find('#empty').hidden = !!selection.length;
  window.scrollTo(0, find('header').offsetHeight);
}

for (const button of [all, motion]) {
  button.onclick = () => {
    search.value = category.value = '';
    filter(button === motion);
  };
}
category.onchange = () => filter(false);
search.oninput = () => filter(motion.ariaPressed === 'true');
for (const [id, name] of [['#mat', 'light'], ['#size', 'large']]) {
  const button = find(id);
  button.onclick = () => {
    artbook.classList.toggle(name);
    [button.textContent, button.dataset.other] = [button.dataset.other!, button.textContent!];
  };
}
find('#prev').onclick = () => openAt(index - 1);
find('#next').onclick = () => openAt(index + 1);
find('#dismiss').onclick = () => viewer.close();
viewer.onclose = () => screen.replaceChildren();
viewer.onkeydown = event => {
  if (event.target instanceof HTMLVideoElement) return;
  if (event.key === 'ArrowRight') openAt(index + 1);
  if (event.key === 'ArrowLeft') openAt(index - 1);
};
