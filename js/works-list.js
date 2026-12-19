/* ============================================================
   works-list.js — 全作品ページの絞り込みと並び替え(推し順 / 新しい順)
   ------------------------------------------------------------
   操作部は HTML では hidden にしておき、ここで表示する。JS が動かない環境では、
   全作品が推し順(works.yml に書いた順)で並んだ一覧になる。
   絞り込みの軸は、操作部の中の data-filter="名前" を付けた要素1つにつき1本(分類のボタンの組・各プルダウン)。
   軸どうしは「かつ」でつなぐ。1つの軸で選べる値は1つ。
   選んでいる値は、ボタンの aria-pressed とプルダウンの選択の1か所だけに持たせる(読み上げと見た目の両方がここを見る)。
   作品の値と公開年月は、一覧の各 li の data-filter-名前 / data-date から読む
   ============================================================ */
(() => {
  'use strict';

  const controls = document.querySelector('.works-controls');
  const list = document.querySelector('.work-grid');
  const status = controls?.querySelector('.works-controls__status') ?? null;
  const clearButton = controls?.querySelector('.works-controls__clear') ?? null;
  if (controls === null || list === null || status === null || clearButton === null) {
    console.warn('works-list.js: 操作部(.works-controls とその状態表示・解除ボタン)か一覧(.work-grid)が見つからないため、絞り込みと並び替えを付けません');
    return;
  }

  // 「全て」を表す値。ボタンの data-value="" とプルダウンの value="" に合わせる
  const ALL = '';
  // li の data-filter-名前 で、1作品の複数の値をつないでいる文字(works/index.html)
  const VALUE_SEPARATOR = ',';

  // HTML に並んだ順が推し順。並び替えのたびにここから並べ直す
  const items = Array.from(list.children);

  // ---------- 並び替え ----------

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

  const sortButtons = Array.from(controls.querySelectorAll('[data-sort]'));

  const pressedButton = (buttons) =>
    buttons.find((button) => button.getAttribute('aria-pressed') === 'true') ?? null;

  const press = (buttons, target) => {
    buttons.forEach((button) => {
      button.setAttribute('aria-pressed', String(button === target));
    });
  };

  // ---------- 絞り込みの軸 ----------
  // 軸は部品の種類(ボタンの組・プルダウン)ごとに作り方が違うが、どれも同じ使い方にする:
  //   key             軸の名前(data-filter の値。li の data-filter-key と対になる)
  //   value()         選んでいる値。ALL なら絞らない
  //   clear()         ALL に戻す
  //   focus()         キーボードの現在地を、この軸の今選んでいるところに移す
  //   update(countOf) 各選択肢の件数を書き直す。countOf(値) は「この軸だけその値に変えたら何件か」。
  //                   0件になる選択肢は選べなくする(選んでも空になるだけなので)
  // 入力の受け方も部品ごとに違うので、作るときに onChange を渡し、選び直されたら軸の中から呼ぶ

  // ボタンを並べた軸(分類)。押してあるボタンの data-value が選んでいる値
  const createButtonAxis = (element, onChange) => {
    const buttons = Array.from(element.querySelectorAll('button[data-value]'));
    // どのボタンにも件数の入れ物がある前提(works/index.html)
    const countLabels = buttons.map((button) => button.querySelector('.works-controls__count'));
    element.addEventListener('click', (event) => {
      const button = event.target instanceof Element ? event.target.closest('button[data-value]') : null;
      if (button === null || button.getAttribute('aria-pressed') === 'true') {
        return;
      }
      press(buttons, button);
      onChange();
    });
    return {
      key: element.dataset.filter,
      value: () => pressedButton(buttons)?.dataset.value ?? ALL,
      clear: () => press(buttons, buttons.find((button) => button.dataset.value === ALL) ?? null),
      focus: () => pressedButton(buttons)?.focus(),
      update: (countOf) => {
        buttons.forEach((button, index) => {
          const count = countOf(button.dataset.value);
          countLabels[index].textContent = String(count);
          button.disabled = count === 0 && button.getAttribute('aria-pressed') !== 'true';
        });
      },
    };
  };

  // プルダウンの軸(ジャンル・遊び方・2D / 3D)。選択肢の文字は「名前 (件数)」にする
  const createSelectAxis = (select, onChange) => {
    const options = Array.from(select.options);
    select.addEventListener('change', onChange);
    return {
      key: select.dataset.filter,
      value: () => select.value,
      clear: () => {
        select.value = ALL;
      },
      focus: () => select.focus(),
      update: (countOf) => {
        options.forEach((option) => {
          const count = countOf(option.value);
          option.textContent = `${option.dataset.label} (${count})`;
          option.disabled = count === 0 && !option.selected;
        });
      },
    };
  };

  // render は下で決める。軸が呼ぶのは画面の操作のときなので、そのときには決まっている
  const handleAxisChange = () => render();
  const axes = Array.from(controls.querySelectorAll('[data-filter]'), (element) =>
    element instanceof HTMLSelectElement
      ? createSelectAxis(element, handleAxisChange)
      : createButtonAxis(element, handleAxisChange));

  // 作品ごとの値。軸の名前 → 値の集まり
  const records = items.map((item) => ({
    item,
    values: new Map(axes.map((axis) => {
      const joined = item.getAttribute(`data-filter-${axis.key}`) ?? '';
      return [axis.key, new Set(joined.split(VALUE_SEPARATOR).filter((value) => value !== ''))];
    })),
  }));

  // selection: 軸の名前 → 選んでいる値
  const matches = (record, selection) =>
    Array.from(selection).every(([key, value]) => value === ALL || record.values.get(key).has(value));

  const countMatching = (selection) =>
    records.filter((record) => matches(record, selection)).length;

  const currentSelection = () => new Map(axes.map((axis) => [axis.key, axis.value()]));

  // ---------- 表示 ----------

  const render = () => {
    const sortName = pressedButton(sortButtons)?.dataset.sort;
    const sorter = SORTERS[sortName];
    if (sorter === undefined) {
      console.warn(`works-list.js: 並べ方 "${sortName}" が SORTERS にありません`);
      return;
    }

    const selection = currentSelection();
    list.append(...sorter(items));
    let shownCount = 0;
    records.forEach((record) => {
      const shown = matches(record, selection);
      record.item.hidden = !shown;
      shownCount += Number(shown);
    });

    axes.forEach((axis) => {
      axis.update((value) => countMatching(new Map(selection).set(axis.key, value)));
    });

    // 選んでいる値は、そのまま画面に出す名前でもある(分類名・ジャンル名など)
    const chosen = Array.from(selection.values()).filter((value) => value !== ALL);
    status.textContent = chosen.length === 0
      ? `全${shownCount}作品を表示中`
      : `${chosen.map((value) => `「${value}」`).join('')} ${shownCount}作品を表示中`;
    clearButton.hidden = chosen.length === 0;
  };

  // 絞り込みの軸のボタンは、それぞれの軸が受ける。ここで受けるのは並び順と、すべて解除
  controls.addEventListener('click', (event) => {
    const button = event.target instanceof Element ? event.target.closest('button') : null;
    if (button === clearButton) {
      axes.forEach((axis) => axis.clear());
      // 解除ボタンは押すと消えるので、キーボードの現在地を、絞り込みの最初の軸(分類の「全て」)に移す
      axes[0]?.focus();
      render();
    } else if (button !== null && sortButtons.includes(button) && button.getAttribute('aria-pressed') !== 'true') {
      press(sortButtons, button);
      render();
    }
  });

  render();
  controls.hidden = false;
})();
