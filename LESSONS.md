# LESSONS.md — このプロジェクトの学び

このファイルは、このプロジェクト固有の「はまった問題・意外な挙動・二度と繰り返したくない失敗」を蓄積する。セッションを跨いで消える記憶の代わりになる、複利で効く資産。

## 運用ルール

- **いつ書く**: 原因調査に15分以上かかった問題を解決した時 / 予想と違う挙動に驚いた時 / 同じ説明を2回した時
- **いつ書かない**: 一般的な言語知識(それはWeb検索で足りる)。ここに書くのは**このプロジェクト・この環境固有**のものだけ
- **形式**: 1問題=1エントリ、5行前後。エッセイではなく事実を書く
- **重複させない**: 似た問題は既存エントリを更新する。新規追加の前に既存タイトルを確認する
- **間違いは消す**: 後で誤りと判明したエントリは修正または削除する。古い誤情報は無いより悪い
- **Claudeへ**: 作業開始前にこのファイルを読むこと。エントリ追加時はこの形式に従うこと

## エントリ形式

```
## <症状が分かる一行タイトル> (YYYY-MM-DD)
- 症状: 何が起きたか
- 原因: 本当の原因は何だったか
- 解決: どう直したか
- 教訓: 次から何に気をつけるか / どう防ぐか
```

---

## 記入例: 「隊員がはぐれる」の正体はダウンだった (2026-07-15)
- 症状: 分隊から1〜2体が離れてその場に留まる。地形を変えてから起きるようになった
- 原因: **はぐれではなく、撃たれてダウンしていた**。地形変更で敵と接敵するようになったのが引き金。ダウンした隊員は移動を止めるだけで、見た目は立ったままだったため、はぐれと区別がつかなかった
- 解決: ダウンしたら横倒しにし、ログを出し、HUDに「健在/ダウン/足止め」の内訳を表示した。1回の再生で即座に切り分けられるようになった
- 教訓: **状態が違うのに見た目が同じだと、症状の説明そのものが誤る**。この件では私(Claude)が実機を見られないまま推測で2回修正し、どちらも的外れだった。再現できない不具合では、修正より先に「状態を区別できる表示」を入れるほうが速い

<!-- ここから下に新しいエントリを追記 -->

## WKWebView の撮影では、ガラスのぼかし・ホバー・CSS の遷移を確かめられず、前回の CSS を読むこともある (2026-12-19)
- 症状: swift + WKWebView(画面外のウィンドウ)の `takeSnapshot` で撮ると、ヘッダーのガラス越しに後ろの文字がくっきり透けた。`getComputedStyle(el, '::before').webkitBackdropFilter` も `""` だった。後日、作品カードのホバーを確かめようとすると、マウス移動を送っても `:hover` が起きず、`:hover` を目印のクラスに置き換えても `opacity` が 0 のまま変わらなかった
- 原因: **`takeSnapshot` は backdrop-filter のぼかしを描画しない**。**描画中の疑似要素については backdrop-filter の計算値を空文字で返す**。**画面外のウィンドウにはマウス移動が届かない**(`isKeyWindow` を true にしても、キーになった通知を送っても同じ)。**CSS の transition が進まず、始点の値で止まる**。どれも CSS の誤りではない
- 解決: ぼかしは実ブラウザで確認してもらう手順を添えて「未検証」とした。ホバーは、CSSOM で `:hover` を `.__hover` に書き換え(規則の位置と詳細度はそのまま)、対象と祖先にクラスを付けて再現した。そのとき `transition: none !important` を足すと値が進む
- 教訓: ガラス・ホバー・遷移をスナップショットで検証しない。値が変わらないときは、まず撮影手段の制限かを切り分ける。また `html { scroll-behavior: smooth }` のページでは `scrollTo` が撮影までに終わらないので、撮影スクリプトでは `behavior: 'instant'` を指定する
- 追記(2026-12-20): CSS を直して組み直した直後の撮影で、幅によって直す前の CSS の結果が出た(段の位置の計算値が、新しい CSS では名前なのに番号のまま)。WKWebView の既定の保存領域が、前回の実行で読んだ CSS をキャッシュから使っていた。`config.websiteDataStore = WKWebsiteDataStore.nonPersistent()` で毎回まっさらな保存領域で開くと直った。CSS を直した後の検証は、キャッシュを使わない撮影で行い、計算値が新しい CSS のものかを1つ確かめてから結果を読む
- 追記2(2026-12-20): ホバー以外でも同じことが起きる。プルダウンを JS で選び直したあとの `getComputedStyle(select).color` が、`:has()` の規則に一致しているのに変化前の白のままだった。`.button` の色の transition が進まないだけだったのを、WebKit の `:has()` の描き直しの不具合と取り違え、CSS の構造まで変えた(`display: none` で描き直させると直って見えたのは、transition が取り消されたため)。**状態で色が変わるものを計測するときは、最初に `*, *::before, *::after { transition: none !important }` を入れる**。「描き直されない」と見えたら、まず transition を疑う
- 追記3(2026-12-23): 画面外のウィンドウでは `document.visibilityState` が hidden になり、`requestAnimationFrame` が1回も呼ばれない。目次の現在地(js/toc.js)が付かず、不具合に見えた。検証のときだけ、`WKUserScript`(atDocumentStart)で rAF を `setTimeout` に置き換える。本番のコードは変えない

## Homebrew の ruby では本番と同じ github-pages が入らない (2026-12-19)
- 症状: `brew install ruby` の Ruby 4.0 で `bundle install` すると、エラーにならず github-pages 223 / Jekyll 3.9.0 という古い版で解決された
- 原因: github-pages 232 以降が依存する commonmarker 0.x が Ruby 4.0 未満を条件にしている。Bundler は黙って条件を満たす古い版を選ぶ
- 解決: `brew install ruby@3.3`(keg-only)を入れ、`PATH="/opt/homebrew/opt/ruby@3.3/bin:$PATH" bundle exec jekyll serve` で動かす。Gemfile は `"~> 232"` で固定した
- 教訓: `bundle install` の後は Gemfile.lock の github-pages / jekyll の版を https://pages.github.com/versions.json と突き合わせる。成功しただけで本番と同じとは限らない

## github-pages は何も書かないとテーマを当て、使わない CSS まで公開する (2026-12-19)
- 症状: 初回の `jekyll build` が `assets/css/style.scss` の変換で止まった(`Invalid US-ASCII character`)。そんなファイルは作っていない
- 原因: github-pages の既定設定が `theme: jekyll-theme-primer` で、テーマの scss を勝手に組み立てていた。止まったのは端末の LANG が未設定で Sass が US-ASCII で読んだため
- 解決: `_config.yml` に `theme: null` を書いてテーマを外した(github-pages の configuration.rb に「明示的に外せる」とある)。Sass を通らなくなり LANG も関係なくなった
- 教訓: Jekyll 3 では `exclude` を書くと既定の除外(Gemfile・vendor など)が消えるので並べ直す。組み立て後は `find _site -type f` で、公開されるファイルが意図どおりかを必ず見る

## Safari で幅を広げると、作品カードの画像の高さがカードごとにずれる (2026-12-19)
- 症状: 幅約1040pxで、作品カードの画像の枠が 268 / 179 / 218px とばらばらになった。開き直した状態の撮影(WKWebView)では 172px で揃い、再現しなかった
- 原因: 幅 1023px 以下(横長カード)から広げたとき、Safari 18.6 が `aspect-ratio` の枠の `min-height: auto` に、横長のときの画像の高さ(枠幅 383px 時)と最小の高さ(180px)を持ち越していた。数値を逆算すると、2枚とも「幅383pxでの画像の高さ」と一致した
- 解決: 画像を `position: absolute; inset: 0` で枠いっぱいに敷き、枠に `min-height: 0` を指定して、中身から高さが決まる経路をなくした
- 教訓: レイアウトのずれが「開き直すと再現しない」ときは、画面幅の区切りをまたいで広げる・縮める操作を疑う。撮影スクリプトの `resize W H` 手順で、区切りの手前から幅を変えて測る

## Liquid の `== blank` は、この Jekyll では空の値を見分けない (2026-12-19)
- 症状: 作品カードで値の無い欄を隠そうと `{% unless value == blank %}` と書いたところ、nil も空文字も「空でない」と判定された
- 原因: `blank` との比較は、値の `blank?` メソッドを呼ぶ仕組み。`blank?` は Rails(ActiveSupport)の拡張で、github-pages の組み立てでは読み込まれない(`Jekyll::Site#process` の後でも `"".respond_to?(:blank?)` は false)。呼べないときは偽になる。さらに Liquid では空文字 `""` も真になるので、`{% if value %}` でも空文字は見分けられない
- 解決: `{% assign v = value | strip %}{% if v != "" %}` と、文字列にそろえてから空文字と比べた(nil・空文字・空白だけ、のどれも空と判定される)
- 教訓: Liquid の空の判定は、素の Liquid で nil・`""`・空白・数値を入れて試してから使う。`blank` / `empty` は Rails 前提の書き方なので避ける

## 固定ヘッダーの中の要素に focus() すると、Safari でページが上へずれる (2026-12-23)
- 症状: スマホ幅のメニューを Esc で閉じると、ページが58px上へ動いた。目次の現在地が1つ前の章に変わったことで気づいた
- 原因: ヘッダーは `html { scroll-padding-top }` で空けた範囲の中に固定されている。`focus()` は対象をその範囲の外へ出そうとしてページを送る(ボタンの上端14px → 72px で、差は58px)
- 解決: `toggle.focus({ preventScroll: true })` にした
- 教訓: 固定ヘッダーの中の要素へ JS で focus するときは `preventScroll` を付け、前後の `scrollY` が同じかを測る
