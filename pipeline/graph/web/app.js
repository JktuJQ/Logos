const $ = (id) => document.getElementById(id);
const element = (tag, text, className) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
};
const title = (o) => o.title ? o.label + ' · ' + o.title : o.label;
function pdfLink(page, text, centerY) {
  const a = element('a', text);
  const params = new URLSearchParams({book: $('library').value});
  a.href = '/book.pdf?' + params + '#page=' + (page + 1);
  if (Number.isFinite(centerY)) {
    const top = Math.round(centerY + (innerHeight - 48) * 3 / 8);
    a.href += '&zoom=100,0,' + top;
  }
  a.target = '_blank';
  a.rel = 'noopener';
  return a;
}
function appendFormulas(container, formulas) {
  if (!formulas?.length) return;
  const list = element('details');
  list.append(element('summary', 'Формулы по ссылкам · ' + formulas.length));
  for (const formula of formulas) {
    list.append(pdfLink(formula.page_idx, '(' + formula.number + ') · лист PDF ' + (formula.page_idx + 1)),
      element('div', formula.text, 'proof-text'));
  }
  container.append(list);
}
function figureImage(figure) {
  const image = element('img', undefined, 'figure-image');
  image.alt = figure.label;
  image.loading = 'lazy';
  image.src = '/figure.png?' + new URLSearchParams({book: $('library').value, id: figure.id});
  return image;
}
function appendFigures(container, figures) {
  if (!figures?.length) return;
  const details = element('details');
  details.append(element('summary', 'Рисунки по ссылкам · ' + figures.length));
  for (const figure of figures) {
    const link = element('button', figure.label, 'object');
    link.onclick = () => show(figure.id);
    const item = element('div');
    item.append(link, figureImage(figure));
    details.append(item);
  }
  container.append(details);
}
async function load(path) {
  const response = await fetch(path);
  if (!response.ok) throw Error('Ошибка загрузки данных · ' + response.status);
  return response.json();
}
let data, sections, selected;
const opened = new Set();
let request = 0;
async function show(id) {
  selected = id;
  for (const button of $('tree').querySelectorAll('[data-object]'))
    button.setAttribute('aria-current', String(button.dataset.object === id));
  const current = ++request;
  try {
    const obj = await load('/api/object?id=' + encodeURIComponent(id) + '&book=' + encodeURIComponent($('library').value));
    if (current !== request) return;
    const path = [];
    for (let section = sections.get(obj.parent_id); section; section = sections.get(section.parent_id))
      path.unshift(section.title);
    const statement = obj.type === 'figure' ? figureImage(obj) : element('div', obj.display_text || obj.text);
    statement.id = 'statement';
    const sourceLink = pdfLink(obj.page_idx, 'Показать в PDF', obj.pdf_center_y);
    sourceLink.className = 'pdf-link';
    $('detail').classList.remove('empty');
    $('detail').replaceChildren(element('div', path.join(' / '), 'trail'),
      element('h2', title(obj)), statement, sourceLink);
    appendFormulas($('detail'), obj.formulas);
    appendFigures($('detail'), obj.figures);
    for (const attachment of [...(obj.proofs || []), ...(obj.notes || [])]) {
      const details = element('details');
      details.append(element('summary', attachment.label),
        element('div', attachment.display_text || attachment.text, 'proof-text'),
        pdfLink(attachment.page_idx, attachment.label + ' в PDF', attachment.pdf_center_y));
      appendFormulas(details, attachment.formulas);
      appendFigures(details, attachment.figures);
      $('detail').append(details);
    }
    if (window.renderMathInElement) window.renderMathInElement($('detail'), {
      delimiters:[{left:'$$',right:'$$',display:true},{left:'$',right:'$',display:false}],
      throwOnError:false,trust:false
    });
  } catch (error) {
    if (current === request) $('detail').textContent = error.message;
  }
}
function draw() {
  const terms = $('search').value.toLocaleLowerCase('ru').trim().split(/\s+/).filter(Boolean);
  const active = new Set();
  const grouped = new Map();
  const chapter = $('chapter').value;
  let count = 0;
  for (const obj of data.objects) {
    let ancestor = sections.get(obj.parent_id);
    while (ancestor && String(ancestor.id) !== chapter) ancestor = sections.get(ancestor.parent_id);
    if (chapter && !ancestor) continue;
    if (!terms.every(term => (title(obj) + ' ' + (obj.display_text || obj.text)).toLocaleLowerCase('ru').includes(term))) continue;
    count++;
    if (!grouped.has(obj.parent_id)) grouped.set(obj.parent_id, []);
    grouped.get(obj.parent_id).push(obj);
    for (let section = sections.get(obj.parent_id); section; section = sections.get(section.parent_id))
      active.add(section.id);
  }
  $('count').textContent = 'Объектов · ' + count;
  function branch(section) {
    const details = element('details');
    details.open = terms.length > 0 || String(section.id) === chapter || opened.has(section.id);
    if (!terms.length) details.addEventListener('toggle', () => {
      if (details.open) opened.add(section.id); else opened.delete(section.id);
    });
    const prefix = section.type === 'chapter' && section.number ? 'Глава ' + section.number + '. ' :
      section.type === 'section' && section.number ? '§ ' + section.number + '. ' : '';
    details.append(element('summary', prefix + section.title));
    for (const child of data.sections.filter(s => s.parent_id === section.id))
      if (!terms.length || active.has(child.id)) details.append(branch(child));
    const list = element('ul');
    for (const obj of grouped.get(section.id) || []) {
      const li = element('li'), button = element('button', title(obj), 'object');
      button.dataset.object = obj.id;
      button.setAttribute('aria-current', String(selected === obj.id));
      button.onclick = () => show(obj.id);
      li.append(button);
      list.append(li);
    }
    details.append(list);
    return details;
  }
  $('tree').replaceChildren(...data.sections
    .filter(s => chapter ? String(s.id) === chapter : s.parent_id == null)
    .filter(s => active.has(s.id)).map(branch));
}
const bookTitles = {
  sidorovAlgebra: 'Абстрактная алгебра',
  zorich1: 'Математический анализ · том I',
  bogopolsky: 'Введение в теорию групп'
};
let bookRequest = 0;
async function openBook() {
  const id = $('library').value, current = ++bookRequest;
  ++request;
  data = undefined;
  selected = undefined;
  opened.clear();
  $('tree').replaceChildren();
  $('chapter').replaceChildren();
  $('count').textContent = '';
  $('detail').classList.add('empty');
  $('detail').textContent = 'Загрузка учебника…';
  try {
    const result = await load('/api/book?book=' + encodeURIComponent(id));
    if (current !== bookRequest) return;
    data = result;
    sections = new Map(data.sections.map(section => [section.id, section]));
    $('book').textContent = $('library').selectedOptions[0].textContent;
    $('search').value = '';
    $('chapter').add(new Option('Весь учебник', ''));
    for (const section of data.sections.filter(s => s.type === 'chapter' || s.parent_id == null))
      $('chapter').add(new Option(section.title, section.id));
    const contents = element('div', undefined, 'contents');
    contents.append(element('h2', $('book').textContent), element('h3', 'Оглавление'));
    for (const option of Array.from($('chapter').options).slice(1)) {
      const button = element('button', option.textContent);
      button.onclick = () => {
        $('chapter').value = option.value;
        draw();
        $('tree').querySelector('summary')?.focus();
      };
      contents.append(button);
    }
    $('detail').replaceChildren(contents);
    draw();
  } catch (error) {
    if (current === bookRequest) $('detail').textContent = error.message;
  }
}
(async () => {
  try {
    const catalog = await load('/api/books');
    for (const book of catalog.books)
      $('library').add(new Option(book.title === book.id ? (bookTitles[book.id] || book.title) : book.title, book.id));
    if (!catalog.books.length) {
      $('detail').textContent = 'В граф ещё не загружены учебники.';
      return;
    }
    $('library').addEventListener('change', openBook);
    for (const [id, event] of [['search', 'input'], ['chapter', 'change']])
      $(id).addEventListener(event, () => { if (data) draw(); });
    await openBook();
  } catch (error) { $('detail').textContent = error.message; }
})();
