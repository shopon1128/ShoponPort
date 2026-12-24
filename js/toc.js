/* ============================================================
   toc.js — 目次で、今読んでいる章を示す(作品ページ共通)
   ------------------------------------------------------------
   data-toc の付いた一覧(本文の横の目次と、スマホ幅のメニューの中の目次)のリンクのうち、
   今読んでいる章のものに aria-current を付ける。水色にするのは CSS。
   見出しが画面の上の方(READING_LINE_RATIO)まで来た章を「今読んでいる章」とする。最初の章より上では、どれも示さない。
   JS が動かない環境では現在地が出ないだけで、目次からの移動はできる
   ============================================================ */
(() => {
  'use strict';

  // 章の上端が、画面の高さのこの割合より上に来たら切り替える。新しい章が画面の半分以上を占めた時点にあたる。
  // ヘッダーのすぐ下まで待つと、画面のほとんどが次の章なのに前の章を示し続け、遅れて見える
  const READING_LINE_RATIO = 0.4;
  // 目次から飛んだ直後は、章の上端がちょうどヘッダーの下に来る。端数のずれで前の章と判定しないための余裕
  const TOLERANCE_PX = 8;

  const links = Array.from(document.querySelectorAll('[data-toc] a[href^="#"]'));
  // 目次は同じ章へのリンクを2つずつ持つので、章ごとに1つにまとめる
  const ids = Array.from(new Set(links.map((link) => link.hash.slice(1))));
  const chapters = ids.map((id) => document.getElementById(id)).filter((chapter) => chapter !== null);
  if (chapters.length === 0) return;

  const root = document.documentElement;
  let currentId = null;
  let isScheduled = false;

  /** 今読んでいる章の id。最初の章より上にいるときは null */
  const findCurrentId = () => {
    // 最後の章が短いと、ページの一番下まで送っても見出しが切り替わる高さまで来ないことがある
    const isAtBottom = window.scrollY > 0
      && window.scrollY + window.innerHeight >= root.scrollHeight - TOLERANCE_PX;
    if (isAtBottom) return chapters[chapters.length - 1].id;

    // 画面がとても低いときも、目次から飛んで止まる位置(CSS の scroll-padding-top)よりは下で判定する。
    // 上にすると、飛んだ先の章に切り替わらない
    const landing = parseFloat(getComputedStyle(root).scrollPaddingTop) + TOLERANCE_PX;
    const line = Math.max(window.innerHeight * READING_LINE_RATIO, landing);
    const passed = chapters.filter((chapter) => chapter.getBoundingClientRect().top <= line);
    return passed.length === 0 ? null : passed[passed.length - 1].id;
  };

  const update = () => {
    isScheduled = false;
    const nextId = findCurrentId();
    if (nextId === currentId) return;
    currentId = nextId;
    links.forEach((link) => {
      if (link.hash.slice(1) === currentId) {
        link.setAttribute('aria-current', 'location');
      } else {
        link.removeAttribute('aria-current');
      }
    });
  };

  /** スクロール中は何度も呼ばれるので、1フレームに1回だけ判定する */
  const schedule = () => {
    if (isScheduled) return;
    isScheduled = true;
    requestAnimationFrame(update);
  };

  window.addEventListener('scroll', schedule, { passive: true });
  // 引き出しの開閉・画像の読み込み・画面幅の変更でも、章の位置は変わる
  new ResizeObserver(schedule).observe(document.body);
  update();
})();
