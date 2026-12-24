/* ============================================================
   works-list.js — 全作品ページの絞り込みと並び替え(推し順 / 新しい順)
   ------------------------------------------------------------
   操作部は HTML では hidden にしておき、ここで表示する。JS が動かない環境では、
   全作品が推し順(works.yml に書いた順)で並んだ一覧になる。
   絞り込みの軸は、操作部の中の data-filter="名前" を付けた要素1つにつき1本(分類のボタンの組・各プルダウン)。
   軸どうしは「かつ」でつなぐ。1つの軸で選べる値は1つ。
   2つまで選べる項目(ジャンル)は、同じ名前の軸を2本並べる。名前だけでは軸を1本に決められないので、選んでいる値は軸ごとに持つ。
   選んでいる値は、操作部のボタンの aria-pressed とプルダウンの選択の1か所だけに持たせる(読み上げと見た目の両方がここを見る)。
   カードのタグは、押されたら軸の値を変えるだけで、選んでいる印は軸から写す。URL の「?名前=値」も同じく軸から写し、
   読むのは開いたときだけにする(TOP のタグからの入口・再読み込み・作品ページから戻ったときのため)。
   作品の値と公開年月は、一覧の各 li の data-filter-名前 / data-date から読む
   ============================================================ */
(() => {
  'use strict';

  const controls = document.querySelector('.works-controls');
  const list = document.querySelector('.work-grid');
  const statusBar = controls?.querySelector('.works-controls__bar') ?? null;
  const status = controls?.querySelector('.works-controls__status') ?? null;
  const clearButton = controls?.querySelector('.works-controls__clear') ?? null;
  if (controls === null || list === null || statusBar === null || status === null || clearButton === null) {
    console.warn('works-list.js: 操作部(.works-controls とその状態表示の行・解除ボタン)か一覧(.work-grid)が見つからないため、絞り込みと並び替えを付けません');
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
  //   key             軸の名前(data-filter の値。li の data-filter-key と対になる)。同じ名前の軸が2本以上あることもある
  //   value()         選んでいる値。ALL なら絞らない
  //   set(値)         選び直す。選択肢に無い値(URL は誰でも書き換えられる)なら ALL にする
  //   focus()         キーボードの現在地を、この軸の今選んでいるところに移す
  //   update(stateOf) 各選択肢の件数と、選べるかどうかを書き直す。stateOf(値) は { count, selectable } を返す
  // 入力の受け方も部品ごとに違うので、作るときに onChange を渡し、選び直されたら軸の中から呼ぶ

  // ボタンを並べた軸(分類)。押してあるボタンの data-value が選んでいる値
  const createButtonAxis = (element, onChange) => {
    const buttons = Array.from(element.querySelectorAll('button[data-value]'));
    // どのボタンにも件数の入れ物がある前提(works/index.html)
    const countLabels = buttons.map((button) => button.querySelector('.works-controls__count'));
    const buttonOf = (value) => buttons.find((button) => button.dataset.value === value) ?? null;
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
      set: (value) => press(buttons, buttonOf(value) ?? buttonOf(ALL)),
      focus: () => pressedButton(buttons)?.focus(),
      update: (stateOf) => {
        buttons.forEach((button, index) => {
          const { count, selectable } = stateOf(button.dataset.value);
          countLabels[index].textContent = String(count);
          button.disabled = !selectable && button.getAttribute('aria-pressed') !== 'true';
        });
      },
    };
  };

  // プルダウンの軸(ジャンル・技術)。選択肢の文字は「名前 (件数)」にする
  const createSelectAxis = (select, onChange) => {
    const options = Array.from(select.options);
    select.addEventListener('change', onChange);
    return {
      key: select.dataset.filter,
      value: () => select.value,
      set: (value) => {
        select.value = options.some((option) => option.value === value) ? value : ALL;
      },
      focus: () => select.focus(),
      update: (stateOf) => {
        options.forEach((option) => {
          const { count, selectable } = stateOf(option.value);
          option.textContent = `${option.dataset.label} (${count})`;
          option.disabled = !selectable && !option.selected;
        });
      },
    };
  };

  // applyFilter は下で決める。軸が呼ぶのは画面の操作のときなので、そのときには決まっている
  const handleAxisChange = () => applyFilter();
  const axes = Array.from(controls.querySelectorAll('[data-filter]'), (element) =>
    element instanceof HTMLSelectElement
      ? createSelectAxis(element, handleAxisChange)
      : createButtonAxis(element, handleAxisChange));

  const axesOf = (key) => axes.filter((axis) => axis.key === key);

  // 作品ごとの値。軸の名前 → 値の集まり
  const records = items.map((item) => ({
    item,
    values: new Map(axes.map((axis) => {
      const joined = item.getAttribute(`data-filter-${axis.key}`) ?? '';
      return [axis.key, new Set(joined.split(VALUE_SEPARATOR).filter((value) => value !== ''))];
    })),
  }));

  // selection: 軸 → 選んでいる値(軸の名前ではなく軸そのものを鍵にする。同じ名前の軸が2本以上あるため)
  const matches = (record, selection) =>
    Array.from(selection).every(([axis, value]) => value === ALL || record.values.get(axis.key).has(value));

  const countMatching = (selection) =>
    records.filter((record) => matches(record, selection)).length;

  const currentSelection = () => new Map(axes.map((axis) => [axis, axis.value()]));

  // その軸だけを value に変えたら何件になるかと、選べるかどうか。
  // 0件になる値は選んでも空になるだけ、同じ名前のほかの軸で選んでいる値は選んでも何も変わらないので、選べなくする。
  // 「全て」は、URL から0件の組み合わせで開いたときにも戻れるように、いつでも選べる
  const optionState = (selection, axis, value) => {
    const count = countMatching(new Map(selection).set(axis, value));
    const taken = axesOf(axis.key).some((other) => other !== axis && selection.get(other) === value);
    return { count, selectable: value === ALL || (count > 0 && !taken) };
  };

  // ---------- カードのタグ ----------
  // data-tag-axis が軸の名前、data-value が値。プルダウンと同じデータから作られるので、どのタグにも対応する軸と選択肢がある

  const tagButtons = Array.from(list.querySelectorAll('button[data-tag-axis]'));

  const updateTags = (selection) => {
    tagButtons.forEach((button) => {
      const { tagAxis, value } = button.dataset;
      const selected = axesOf(tagAxis).some((axis) => selection.get(axis) === value);
      button.setAttribute('aria-pressed', String(selected));
    });
  };

  // 選んでいるタグをもう一度押したら、その値の軸だけ解除する。
  // 選んでいないタグなら、空いている軸に入れる。空きが無ければ最後の軸(ジャンル2)と入れ替え、先に選んだ方を残す
  const toggleTag = (key, value) => {
    const candidates = axesOf(key);
    const holder = candidates.find((axis) => axis.value() === value);
    if (holder !== undefined) {
      holder.set(ALL);
      return;
    }
    const target = candidates.find((axis) => axis.value() === ALL) ?? candidates.at(-1);
    target?.set(value);
  };

  list.addEventListener('click', (event) => {
    const button = event.target instanceof Element ? event.target.closest('button[data-tag-axis]') : null;
    if (button === null) {
      return;
    }
    toggleTag(button.dataset.tagAxis, button.dataset.value);
    applyFilter();
    // 一覧の下の方で押すと、何で絞ったかも件数も画面の外なので、見える所まで戻す(見えていれば動かない)
    statusBar.scrollIntoView({ block: 'nearest' });
  });

  // ---------- URL ----------
  // 「?軸の名前=値」。同じ名前の軸で2つ選んでいるときは「?genres=値&genres=値」と、名前を繰り返す。
  // TOP のタグのリンク(_includes/work-card.html)も同じ形で開く

  const readSelectionFromUrl = () => {
    const params = new URLSearchParams(location.search);
    new Set(axes.map((axis) => axis.key)).forEach((key) => {
      const values = [...new Set(params.getAll(key))];   // 同じ値の繰り返しは1つにまとめる
      axesOf(key).forEach((axis, index) => axis.set(values[index] ?? ALL));
    });
  };

  // 履歴は増やさない。絞り込みのたびに増やすと、戻るボタンで前のページへ戻るまでに何度も押すことになるため
  const writeSelectionToUrl = (selection) => {
    const url = new URL(location.href);
    axes.forEach((axis) => url.searchParams.delete(axis.key));
    selection.forEach((value, axis) => {
      if (value !== ALL) {
        url.searchParams.append(axis.key, value);
      }
    });
    history.replaceState(history.state, '', url);
  };

  // ---------- 表示 ----------

  // 並べ直すと、カードの中にあるキーボードの現在地が外れるので、絞り込みとは分けて、並び順を変えたときだけ行う
  const applySort = () => {
    const sortName = pressedButton(sortButtons)?.dataset.sort;
    const sorter = SORTERS[sortName];
    if (sorter === undefined) {
      console.warn(`works-list.js: 並べ方 "${sortName}" が SORTERS にありません`);
      return;
    }
    list.append(...sorter(items));
  };

  const applyFilter = () => {
    const selection = currentSelection();
    let shownCount = 0;
    records.forEach((record) => {
      const shown = matches(record, selection);
      record.item.hidden = !shown;
      shownCount += Number(shown);
    });

    axes.forEach((axis) => {
      axis.update((value) => optionState(selection, axis, value));
    });
    updateTags(selection);

    // 選んでいる値は、そのまま画面に出す名前でもある(分類名・ジャンル名など)
    const chosen = Array.from(selection.values()).filter((value) => value !== ALL);
    status.textContent = chosen.length === 0
      ? `全${shownCount}作品を表示中`
      : `${chosen.map((value) => `「${value}」`).join('')} ${shownCount}作品を表示中`;
    clearButton.hidden = chosen.length === 0;

    // 最後に行う。Safari は短い間に何度も書き換えると例外を投げるので(10秒に100回まで)、
    // そのときも画面の表示は正しく終わっているように
    writeSelectionToUrl(selection);
  };

  // 絞り込みの軸のボタンは、それぞれの軸が受ける。ここで受けるのは並び順と、すべて解除
  controls.addEventListener('click', (event) => {
    const button = event.target instanceof Element ? event.target.closest('button') : null;
    if (button === clearButton) {
      axes.forEach((axis) => axis.set(ALL));
      // 解除ボタンは押すと消えるので、キーボードの現在地を、絞り込みの最初の軸(分類の「全て」)に移す
      axes[0]?.focus();
      applyFilter();
    } else if (button !== null && sortButtons.includes(button) && button.getAttribute('aria-pressed') !== 'true') {
      press(sortButtons, button);
      applySort();
    }
  });

  readSelectionFromUrl();
  applyFilter();
  controls.hidden = false;
  tagButtons.forEach((button) => {
    button.disabled = false;
  });
})();
