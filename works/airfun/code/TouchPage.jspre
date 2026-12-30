// スマホとタブレットで遊ぶための、ページの側の準備。PC では何もしない
(function () {
  // 描く細かさの上限(短いほうの辺のピクセル数)。端末の細かさのまま描くと、画面の大きいタブレットで重くなる
  var MAX_SHORT_SIDE = 1080;
  var PAGE_CLASS = 'touch-page';

  // iPad の Safari は自分を Mac だと名乗り、Android のタブレットは Linux の PC だと名乗ることがある。
  // Mac にもノート PC にも触れる画面の機種があるので、触れるかどうかだけでは決めず、主な操作が指かどうかも見る。
  // iPad は、トラックパッドをつないでも、主な操作は指のまま
  function isTablet() {
    return /Macintosh|Linux/.test(navigator.userAgent)
      && navigator.maxTouchPoints >= 2
      && matchMedia('(pointer: coarse)').matches;
  }

  if (isTablet()) {
    // Unity はこれを見て Application.isMobilePlatform を決める。このままだと、タブレットが PC として扱われる
    Module['SystemInfo'].mobile = true;
  }
  if (!Module['SystemInfo'].mobile) {
    return;
  }

  var shortSide = Math.min(screen.width, screen.height);
  Module['devicePixelRatio'] = Math.min(window.devicePixelRatio || 1, MAX_SHORT_SIDE / shortSide);

  if (!document.querySelector('meta[name="viewport"]')) {
    var viewport = document.createElement('meta');
    viewport.name = 'viewport';
    viewport.content = 'width=device-width, initial-scale=1, user-scalable=no';
    document.head.appendChild(viewport);
  }

  // Unity の標準のページは、タブレットでは小さな窓の中にゲームを出す。ボタンを押しやすいよう、画面いっぱいに広げる。
  // 指を滑らせたり、続けて押したりしたときに、ページが動く・拡大される・文字が選ばれるのも止める
  var style = document.createElement('style');
  style.textContent =
    'html, body { overflow: hidden; overscroll-behavior: none; }' +
    '.' + PAGE_CLASS + ' { position: fixed !important; left: 0 !important; top: 0 !important;' +
    ' width: 100% !important; height: 100% !important; transform: none !important;' +
    ' touch-action: none; -webkit-user-select: none; user-select: none;' +
    ' -webkit-touch-callout: none; -webkit-tap-highlight-color: transparent; }' +
    '.' + PAGE_CLASS + ' > canvas { width: 100% !important; height: 100% !important; }' +
    '.' + PAGE_CLASS + ' > #unity-footer { display: none; }';
  document.head.appendChild(style);
  Module['canvas'].parentElement.classList.add(PAGE_CLASS);

  // iPhone と iPad の Safari は、user-scalable=no を守らない
  document.addEventListener('gesturestart', function (event) {
    event.preventDefault();
  });
})();
