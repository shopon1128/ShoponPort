/* ============================================================
   header.js — スマホ幅のメニュー開閉(全ページ共通)
   ------------------------------------------------------------
   開閉ボタンは HTML では hidden にしておき、ここで表示する。
   JS が動かない環境ではボタンが出ない代わりにメニューが常に開いたままになり、
   どの幅でもページを移動できる。
   開閉の状態は、ボタンの aria-expanded(読み上げ用)とヘッダーの data-menu(見た目用)に持たせる。
   PC幅では CSS がメニューを常に横並びで表示するので、data-menu は見た目に影響しない
   ============================================================ */
(() => {
  'use strict';

  // ヘッダーは全ページにある前提。部品が欠けたページでは開閉を付けず(メニューは開いたまま見える)、
  // 黙って終わらないよう警告を出す
  const header = document.querySelector('.site-header');
  const toggle = header?.querySelector('.menu-toggle') ?? null;
  // ボタンとメニューの結び付きは、HTML の aria-controls の1か所だけで決める
  const navId = toggle?.getAttribute('aria-controls') ?? null;
  const nav = navId === null ? null : document.getElementById(navId);
  if (header === null || toggle === null || nav === null) {
    console.warn('header.js: ヘッダー・開閉ボタン・aria-controls が指すメニューのどれかが見つからないため、開閉を付けません');
    return;
  }

  const isOpen = () => header.dataset.menu === 'open';

  const setOpen = (open) => {
    header.dataset.menu = open ? 'open' : 'closed';
    toggle.setAttribute('aria-expanded', String(open));
  };

  toggle.addEventListener('click', () => {
    setOpen(!isOpen());
  });

  // メニューのリンクを押したら閉じる。同じページ内へ移動したとき、メニューが開いたまま残らないように
  nav.addEventListener('click', (event) => {
    if (event.target instanceof Element && event.target.closest('a') !== null) {
      setOpen(false);
    }
  });

  // Esc で閉じ、キーボード操作の現在地をボタンへ戻す
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && isOpen()) {
      setOpen(false);
      toggle.focus();
    }
  });

  // メニューの外を押したら閉じる
  document.addEventListener('click', (event) => {
    if (isOpen() && event.target instanceof Node && !header.contains(event.target)) {
      setOpen(false);
    }
  });

  setOpen(false);
  toggle.hidden = false;
})();
