/* ============================================================
   skill-note.js — スキルのタイルを押したときに、補足の小窓を開閉する(TOPページ)
   ------------------------------------------------------------
   小窓が出る条件は2つあり、互いに独立している(css/top.css の「条件1」「条件2」)。
     条件1 押して開いた: ボタンの aria-expanded。ここで切り替える。タッチとキーボード用
     条件2 カーソルを重ねている: CSS の :hover だけで決まる。ここが関わるのは、
           Esc で閉じたタイルに data-note-dismissed を付け、カーソルが離れたら外すことだけ
   JS が動かない環境でも、カーソルを重ねれば補足は読める
   ============================================================ */
(() => {
  'use strict';

  const TRIGGER_SELECTOR = '.skill__trigger';
  const NOTE_SELECTOR = '.skill__note';
  const HOVERED_SKILL_SELECTOR = '.skill:hover';
  const DISMISSED_ATTR = 'data-note-dismissed';

  const triggers = document.querySelectorAll(TRIGGER_SELECTOR);
  if (triggers.length === 0) return;

  // ボタンと小窓の結び付きは、HTML の aria-controls で決まる。指す先が無いと、読み上げでは
  // 何が開いたのか分からなくなるので、黙って続けずに警告を出す
  triggers.forEach((trigger) => {
    if (document.getElementById(trigger.getAttribute('aria-controls') ?? '') === null) {
      console.warn('skill-note.js: aria-controls が指す小窓が見つかりません', trigger);
    }
  });

  const setOpen = (trigger, open) => {
    trigger.setAttribute('aria-expanded', String(open));
  };

  /** except 以外の小窓をすべて閉じる。同時に開くのは1つまでにして、小窓どうしが重ならないようにする */
  const closeAll = (except = null) => {
    triggers.forEach((trigger) => {
      if (trigger !== except) setOpen(trigger, false);
    });
  };

  // タイルを押したら、その小窓を開閉する。それ以外の場所を押したら、すべて閉じる。
  // ただし開いている小窓の中を押したときは、読んでいる途中なので閉じない
  document.addEventListener('click', (event) => {
    if (!(event.target instanceof Element)) return;

    const trigger = event.target.closest(TRIGGER_SELECTOR);
    if (trigger !== null) {
      const willOpen = trigger.getAttribute('aria-expanded') !== 'true';
      closeAll(trigger);
      setOpen(trigger, willOpen);
      // 小窓はタイルの真上に出るので、画面の上の方のタイルではヘッダーの下に隠れる。
      // 隠れているときだけ見える位置までずらす(ヘッダーの高さは html の scroll-padding-top が考慮する)
      if (willOpen) {
        document.getElementById(trigger.getAttribute('aria-controls') ?? '')?.scrollIntoView({ block: 'nearest' });
      }
      return;
    }

    if (event.target.closest(NOTE_SELECTOR) === null) closeAll();
  });

  // Esc で、押して開いた小窓(条件1)も、カーソルを重ねて出ている小窓(条件2)も閉じる。
  // 条件2は CSS の :hover が決めているので、カーソルが離れるまで目印を付けて外す
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;

    closeAll();
    document.querySelectorAll(HOVERED_SKILL_SELECTOR).forEach((skill) => {
      skill.setAttribute(DISMISSED_ATTR, '');
    });
  });

  // カーソルがタイルから離れたら目印を外し、次に重ねたときはまた小窓が出るようにする。
  // pointerleave は親へ伝わらないので、document の capture 段階で受け取る
  document.addEventListener('pointerleave', (event) => {
    if (event.target instanceof Element && event.target.hasAttribute(DISMISSED_ATTR)) {
      event.target.removeAttribute(DISMISSED_ATTR);
    }
  }, true);
})();
