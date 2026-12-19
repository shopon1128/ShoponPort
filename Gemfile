source "https://rubygems.org"

# GitHub Pages が公開時に使うのと同じ版の Jekyll とプラグインで、手元でも組み立てて確かめるため。
# 版は https://pages.github.com/versions.json に合わせる。
# 232 は Ruby 4.0 未満でしか入らない(依存する commonmarker の条件)ので、Ruby 3.3 で動かす
gem "github-pages", "~> 232", group: :jekyll_plugins

# Ruby 3.0 以降は標準から外れたため、手元で jekyll serve を動かすのに必要
gem "webrick"
