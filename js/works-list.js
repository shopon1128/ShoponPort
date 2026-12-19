/* ============================================================
   works-list.js — 全作品ページの絞り込み(分類)と並び替え(推し順 / 新しい順)
   ------------------------------------------------------------
   操作部は HTML では hidden にしておき、ここで表示する。JS が動かない環境では、
   全作品が推し順(works.yml に書いた順)で並んだ一覧になる。
   選んでいる分類と並び順は、ボタンの aria-pressed の1か所だけに持たせる(読み上げと見た目の両方がここを見る)。
   作品の分類と公開年月は、一覧の各 li の data-category / data-date から読む
   ============================================================ */
(() => {
  'use strict';

  const controls = document.querySelector('.works-controls');
  const list = document.querySelector('.work-grid');
  if (controls === null || list === null) {
    console.warn('works-list.js: 操作部(.works-controls)か一覧(.work-grid)が見つからないため、絞り込みと並び替えを付けません');
    return;
  }

  // HTML に並んだ順が推し順。並び替えのたびにここから並べ直す
  const items = Array.from(list.children);

  // 年月の無い作品は公開前の制作中なので、新しい順では先頭に置く
  const compareNewest = (a, b) => {
    const dateA = a.dataset.date;
    const dateB = b.dataset.date;
    if (dateA === undefined || dateB === undefined) {
      return Number(dateA !== undefined) - Number(dateB !== undefined);
    }
    // "2026-07" の形なので、文字列の大小がそのまま年月の前後になる
    return dateB.localeCompare(dateA);
  };

  // 並べ方の名前は、ボタンの data-sort と一致させる。
  // sort は同じ値どうしの順を保つので、同じ年月の作品は推し順のまま並ぶ
  const SORTERS = {
    pick: (works) => works,
    date: (works) => [...works].sort(compareNewest),
  };

  const sortButtons = controls.querySelectorAll('[data-sort]');
  const categoryButtons = controls.querySelectorAll('[data-category]');

  const pressedValue = (buttons, key) =>
    Array.from(buttons).find((button) => button.getAttribute('aria-pressed') === 'true')?.dataset[key] ?? null;

  const press = (buttons, target) => {
    buttons.forEach((button) => {
      button.setAttribute('aria-pressed', String(button === target));
    });
  };

  const render = () => {
    const sortName = pressedValue(sortButtons, 'sort');
    const sorter = SORTERS[sortName];
    if (sorter === undefined) {
      console.warn(`works-list.js: 並べ方 "${sortName}" が SORTERS にありません`);
      return;
    }
    // "" は「全て」
    const category = pressedValue(categoryButtons, 'category') ?? '';

    list.append(...sorter(items));
    items.forEach((item) => {
      item.hidden = category !== '' && item.dataset.category !== category;
    });
  };

  controls.addEventListener('click', (event) => {
    const button = event.target instanceof Element ? event.target.closest('button') : null;
    if (button === null || button.getAttribute('aria-pressed') === 'true') {
      return;
    }
    if (button.dataset.sort !== undefined) {
      press(sortButtons, button);
    } else if (button.dataset.category !== undefined) {
      press(categoryButtons, button);
    } else {
      return;
    }
    render();
  });

  render();
  controls.hidden = false;
})();
