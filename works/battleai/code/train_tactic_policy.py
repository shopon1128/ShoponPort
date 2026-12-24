"""戦術選択層の模倣学習(behavioral cloning).

tactic_log.csv の (観測 → 選ばれた戦術) を教師データとして、
線形softmax(多項ロジスティック回帰)で「教師AIの判断」を再現する方策を学習する。

出力の重みは ml/bridge/tactic_policy.json に書き出し、Unity側が読んで Learned ブレインとして教師を模倣する。

精度は「試合ごと」に分けた交差検証で測る。同じ試合の判断は0.25秒おきで前後がほぼ同じ観測になるため、
行単位で分けると検証用の行の直前・直後が学習側に入り、精度が水増しされる(v4/v5 の 97%・99% はこの分け方)。
相手の性格ごとに強さが違うので、相手が分かるときは各分割に相手が均等に入るようにする。
書き出す重みは、交差検証とは別に、全データで学習し直したもの。

使い方(v6 段階4。段階2の基準線で集めた Snipe の判断。v7 の区切りでアーカイブへ移した。Docs/v7Plan.md 6章):
    ml/.venv/bin/python ml/train_tactic_policy.py --teacher pro_optimized_v3 \
        --log MetricsLogs/archive/tactic_log_before_v7.csv \
        --battle-data MetricsLogs/archive/battle_data_before_v7.csv \
        --sessions 20261011-134934 20261011-142204 20261011-155335 20261011-163412 20261011-172428 \
        --opponents bot_standard bot_rusher bot_camper bot_slippery
旧形式(v4/v5 の教師データ)を測り直すとき:
    ml/.venv/bin/python ml/train_tactic_policy.py --teacher pro_optimized_v1 \
        --log MetricsLogs/archive/tactic_log_before_v6prep.csv --out <書き出し先> --report <レポート先>
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix
from sklearn.model_selection import StratifiedGroupKFold

from teacher_data import MATCH_ID, OPPONENT, load_teacher_data

LOG_PATH = Path(__file__).parent.parent / "MetricsLogs" / "tactic_log.csv"
OUT_PATH = Path(__file__).parent / "bridge" / "tactic_policy.json"
REPORT_PATH = Path(__file__).parent / "imitation_report.json"

# 観測の列は CSV のヘッダから取る(TacticLogger.OBS_NAMES が単一情報源)。
# v6 で観測の意味と列名が変わったため(dist → dist_believed など。Docs/v6PrepChanges.md の C14)、
# ここに列名を固定で持つと、新旧どちらかのCSVで読めなくなる
OBS_FIRST_AFTER = "tick"  # 観測の列はこの列の直後から始まる
VALID_PREFIX = "valid_"  # 観測の列はこの接頭辞の列の手前で終わる
CURRENT_PREFIX = "cur_"  # 今の戦術(one-hot)の列の接頭辞
INVINCIBLE = "invincible"  # 相手が無敵か(実行時はこのとき離脱を強制する)
# 戦術7種(C#側 TacticCatalog.ALL と同順)。この順序が方策の出力インデックスになる
TACTICS = ["search", "approach", "assault", "ambush", "attack", "feint", "retreat"]
RETREAT_INDEX = TACTICS.index("retreat")
UNLEARNED_BIAS = -1e9  # 教師に一度も出なかった戦術の仮のバイアス(seed_unlearned_tactics で置き換える)
# 教師に一度も出なかった戦術の重みを、どの戦術から写すか。
# 強襲は「ダッシュで一気に詰める接近」で、接近と同じ場面で効く。接近のスコアに沿わせると、進化の候補が強襲を試しやすい
UNLEARNED_SEED = {"assault": "approach"}
# 写した戦術のバイアスを、写し元よりこれだけ下げる(両方が有効な場面では、出発点で必ず写し元が勝つ)
UNLEARNED_MARGIN = 1.0

SEED = 42
DEF_FOLDS = 5
MAX_ITER = 2000
REGULARIZATION_C = 1.0


def main() -> None:
    parser = argparse.ArgumentParser(description="戦術選択の模倣学習(線形softmax)")
    #旧CSVには複数の教師の行があるため、既定値で黙って別の教師を学ばないように必須にする
    parser.add_argument("--teacher", required=True, help="模倣する教師のai_type")
    parser.add_argument(
        "--log", type=Path, default=LOG_PATH,
        help="教師データのCSV(v4/v5 は archive/tactic_log_before_v6prep.csv、v6 は archive/tactic_log_before_v7.csv を指定)",
    )
    parser.add_argument("--battle-data", type=Path, help="相手の性格を付けるための battle_data.csv")
    parser.add_argument("--sessions", nargs="+", help="使う測定のセッションID(試合IDのうち連番の手前)")
    parser.add_argument("--opponents", nargs="+", help="使う相手(battle_data.csv の opponent 列の値)")
    parser.add_argument("--folds", type=int, default=DEF_FOLDS, help="交差検証の分割数")
    parser.add_argument(
        "--out", type=Path,
        help=f"重みの書き出し先(省略時は Unity が読む {OUT_PATH}。旧形式のログでは指定が必須)",
    )
    parser.add_argument("--report", type=Path, default=REPORT_PATH, help="精度レポート(JSON)の書き出し先")
    args = parser.parse_args()

    df, data_report = load_teacher_data(args.log, args.teacher, args.battle_data, args.sessions, args.opponents)
    print(f"教師 {args.teacher}\n{data_report.describe()}")
    #旧形式の観測は v6 と意味が違う(dist と dist_believed など)。Unity は長さしか確かめないため、
    #旧形式で学んだ重みが bridge に入ると、意味の違う観測のまま黙って動いてしまう
    if args.out is None:
        if data_report.is_legacy:
            raise SystemExit("旧形式のログでは --out を指定してください(bridge を旧形式の重みで上書きしないため)")
        args.out = OUT_PATH

    features = feature_columns(df)
    valid_columns = [VALID_PREFIX + t for t in TACTICS]
    current_columns = [CURRENT_PREFIX + t for t in TACTICS]
    print(f"観測 {len(features)}次元: {', '.join(features)}")
    unknown = sorted(set(df["chosen"]) - set(TACTICS))
    if unknown:
        raise SystemExit(f"知らない戦術名があります: {unknown}")

    x = df[features].to_numpy(dtype=np.float64)
    #戦術名を固定インデックス(TACTICS順)へ。教師に出現しない戦術があっても順序を保つ
    y = df["chosen"].map({t: i for i, t in enumerate(TACTICS)}).to_numpy()
    valid = df[valid_columns].to_numpy(dtype=bool)
    current = df[current_columns].to_numpy().argmax(axis=1)
    invincible = df[INVINCIBLE].to_numpy() > 0
    groups = df[MATCH_ID].to_numpy()
    has_opponent = OPPONENT in df.columns
    opponents = df[OPPONENT].to_numpy() if has_opponent else np.full(len(df), "unknown")

    #実行時は有効な戦術からしか選ばないので、教師の選択が無効だった行は方策が当てようがない
    chosen_invalid = int((~valid[np.arange(len(y)), y]).sum())
    print(f"教師の選択が有効マスクの外だった行: {chosen_invalid}")

    folds = cross_validate(x, y, valid, current, invincible, groups, opponents, args.folds, len(features))
    summary = summarize_folds(folds)
    oof_pred = np.empty_like(y)
    for fold in folds:
        oof_pred[fold["test_index"]] = fold["pred"]
    print_summary(summary, args.folds)
    per_class = per_class_recall(y, oof_pred)
    per_opponent = accuracy_by_group(y, oof_pred, opponents) if has_opponent else {}
    matrix = confusion_matrix(y, oof_pred, labels=list(range(len(TACTICS))))
    print_details(per_class, per_opponent, matrix)

    #書き出す重みは全データで学習し直す(交差検証は精度を測るためだけ)
    model = fit_model(x, y)
    weights, biases, unlearned = build_policy(model, len(features))
    train_acc = float((predict_runtime(x, valid, invincible, weights, biases) == y).mean())
    print(f"\n全データで学習した方策の訓練精度(実行時と同じ選び方): {train_acc:.1%}")
    for name, bias in unlearned.items():
        print(f"教師に一度も出なかった戦術 {name}: {UNLEARNED_SEED[name]} の重みを写し、バイアスを {UNLEARNED_MARGIN} 下げた({bias:.2f})")
    write_policy(args.out, args.teacher, features, weights, biases)

    write_report(args.report, {
        "teacher": args.teacher,
        "log": str(args.log),
        "sessions": args.sessions,
        "opponents": args.opponents,
        "data": vars(data_report),
        "features": features,
        "chosen_invalid_rows": chosen_invalid,
        "folds": args.folds,
        "cv": summary,
        "per_class_recall": per_class,
        "per_opponent_accuracy": per_opponent,
        "confusion_matrix": {"labels": TACTICS, "rows_true_cols_pred": matrix.tolist()},
        "train_accuracy_full_data": train_acc,
        "unlearned_biases": unlearned,
    })


def feature_columns(a_df: pd.DataFrame) -> list[str]:
    """CSV のヘッダから観測の列名を取り出す(tick の直後から valid_* の手前まで)."""
    columns = list(a_df.columns)
    start = columns.index(OBS_FIRST_AFTER) + 1
    end = next(i for i, name in enumerate(columns) if name.startswith(VALID_PREFIX))
    return columns[start:end]


def fit_model(a_x: np.ndarray, a_y: np.ndarray) -> LogisticRegression:
    """多項ロジスティック回帰=線形softmax。特徴は概ね[0,1]なので標準化なしでそのまま学習する."""
    model = LogisticRegression(max_iter=MAX_ITER, C=REGULARIZATION_C)
    model.fit(a_x, a_y)
    return model


def build_policy(a_model: LogisticRegression, a_n_features: int) -> tuple[list, list, dict]:
    """学習したモデルを、Unity が読む7戦術分の (重み, バイアス) にする.

    教師に一度も出なかった戦術は、似た戦術から写す(seed_unlearned_tactics)。
    3つ目の戻り値は {戦術名: 置いたバイアス}。
    """
    weights, biases = expand_to_all_classes(a_model, a_n_features)
    unlearned = [i for i in range(len(TACTICS)) if i not in set(a_model.classes_)]
    seed_unlearned_tactics(weights, biases, unlearned)
    return weights, biases, {TACTICS[i]: biases[i] for i in unlearned}


def seed_unlearned_tactics(a_weights: list, a_biases: list, a_unlearned: list[int]) -> None:
    """教師に一度も出なかった戦術に、似た戦術の重みを写し、バイアスを UNLEARNED_MARGIN 下げる(その場で書き換える).

    -1e9 のままだと、進化(CMA-ES)はこの戦術にまず届かない。v6 では、Snipe の体では選べなかった強襲を、
    体を変えて選べるようにしたうえで進化に探させる(v6Plan 8.5d)。
    「どの判断の最高スコアよりも下」に置く案は、強襲が有効になる場面では勝つ戦術と 4〜10 離れてしまい、
    初期の候補の約6%しか強襲を試さなかった(検証前レビュー)。写し元に沿わせると、出発点の判断を変えずに試されやすくなる。
    """
    for index in a_unlearned:
        name = TACTICS[index]
        if name not in UNLEARNED_SEED:
            raise SystemExit(f"教師に出なかった戦術 {name} の写し元が UNLEARNED_SEED にありません")
        source = TACTICS.index(UNLEARNED_SEED[name])
        if source in a_unlearned:
            raise SystemExit(f"写し元の {UNLEARNED_SEED[name]} も教師に出ていません")
        a_weights[index] = list(a_weights[source])
        a_biases[index] = a_biases[source] - UNLEARNED_MARGIN


def predict_runtime(
    a_x: np.ndarray, a_valid: np.ndarray, a_invincible: np.ndarray, a_weights: list, a_biases: list
) -> np.ndarray:
    """Unity の EnemyAIPro.ChooseByPolicy と同じ選び方で戦術を選ぶ.

    相手が無敵で離脱が有効なら離脱(公平性ルールとして手書きのまま)。
    それ以外は、有効な戦術の中で線形スコアが最大のもの。
    """
    scores = a_x @ np.asarray(a_weights).T + np.asarray(a_biases)
    scores = np.where(a_valid, scores, -np.inf)
    pred = scores.argmax(axis=1)
    forced_retreat = a_invincible & a_valid[:, RETREAT_INDEX]
    pred[forced_retreat] = RETREAT_INDEX
    return pred


def cross_validate(
    a_x: np.ndarray,
    a_y: np.ndarray,
    a_valid: np.ndarray,
    a_current: np.ndarray,
    a_invincible: np.ndarray,
    a_groups: np.ndarray,
    a_opponents: np.ndarray,
    a_folds: int,
    a_n_features: int,
) -> list[dict]:
    """試合ごとに分けた交差検証。分割ごとに、方策と2つのベースラインの精度を測る."""
    splitter = StratifiedGroupKFold(n_splits=a_folds, shuffle=True, random_state=SEED)
    results = []
    for train_index, test_index in splitter.split(a_x, a_opponents, a_groups):
        model = fit_model(a_x[train_index], a_y[train_index])
        #書き出す方策と同じ作り方にする(出なかった戦術も同じく写す)
        weights, biases, _ = build_policy(model, a_n_features)
        pred = predict_runtime(a_x[test_index], a_valid[test_index], a_invincible[test_index], weights, biases)
        #マスクを掛けない素の予測(sklearn の predict と同じ)。マスクがどれだけ効いているかを見るため
        raw = model.predict(a_x[test_index])
        y_test = a_y[test_index]
        valid = a_valid[test_index]
        current = a_current[test_index]
        frequency = np.bincount(a_y[train_index], minlength=len(TACTICS))
        #「常に最頻の戦術」と「今の戦術を続ける」。判断の大半は前回と同じなので、後者を超えないと意味が薄い
        majority = frequency.argmax()
        #有効な戦術のうち、学習側で最も多く選ばれたもの(マスクだけでどこまで当たるか)
        masked_majority = np.where(valid, frequency, -1).argmax(axis=1)
        #(有効マスク, 今の戦術) ごとに学習側で最も多かった選択。観測の他の次元を使わずにどこまで当たるか
        table = lookup_table_predict(
            a_valid[train_index], a_current[train_index], a_y[train_index], valid, current, masked_majority
        )
        rows = rule_masks(y_test, valid, current, a_invincible[test_index])
        results.append({
            "test_index": test_index,
            "pred": pred,
            "test_rows": len(test_index),
            "test_matches": len(set(a_groups[test_index])),
            "errors": int((pred != y_test).sum()),
            "runtime": float((pred == y_test).mean()),
            "raw": float((raw == y_test).mean()),
            "majority": float((y_test == majority).mean()),
            "masked_majority": float((y_test == masked_majority).mean()),
            "continue": float((y_test == current).mean()),
            "mask_current_table": float((y_test == table).mean()),
            **{f"{name}_rows": int(mask.sum()) for name, mask in rows.items()},
            **{f"{name}_runtime": accuracy_on(pred, y_test, mask) for name, mask in rows.items()},
            **{f"{name}_table": accuracy_on(table, y_test, mask) for name, mask in rows.items()},
        })
    return results


def rule_masks(a_y: np.ndarray, a_valid: np.ndarray, a_current: np.ndarray, a_invincible: np.ndarray) -> dict:
    """精度を分けて見るための行の絞り込み.

    有効な戦術が1つだけの行と、無敵で離脱を強制する行は、方策の出来に関係なく正解になる(ルールで決まる行)。
    今の戦術が無効になって切り替えた行も、ほぼマスクで決まる。方策そのものの出来はそれ以外の行で見る。
    """
    rows = np.arange(len(a_y))
    decided_by_rule = (a_valid.sum(axis=1) == 1) | (a_invincible & a_valid[:, RETREAT_INDEX])
    switched = a_y != a_current
    current_still_valid = a_valid[rows, a_current]
    return {
        #教師が戦術を切り替えた判断(「続ける」は定義上ここで0%になる)
        "switch": switched,
        #ルールで決まらない判断
        "free": ~decided_by_rule,
        #今の戦術がまだ選べるのに、教師が自分から切り替えた判断(いちばん難しい)
        "voluntary_switch": switched & current_still_valid & ~decided_by_rule,
        #教師の選択が有効マスクの中にある判断(外の行は実行時の選び方では当てようがない)
        "in_mask": a_valid[rows, a_y],
    }


def lookup_table_predict(
    a_train_valid: np.ndarray,
    a_train_current: np.ndarray,
    a_train_y: np.ndarray,
    a_valid: np.ndarray,
    a_current: np.ndarray,
    a_fallback: np.ndarray,
) -> np.ndarray:
    """(有効マスク, 今の戦術) → 学習側の最頻の選択、の対応表で予測する(学習側に無い組は a_fallback)."""
    train_keys = pd.Series(list(map(tuple, np.column_stack([a_train_valid, a_train_current]))))
    best = pd.DataFrame({"key": train_keys, "y": a_train_y}).groupby("key")["y"].agg(lambda s: s.value_counts().idxmax())
    keys = pd.Series(list(map(tuple, np.column_stack([a_valid, a_current]))))
    return keys.map(best).fillna(pd.Series(a_fallback)).to_numpy(dtype=int)


def accuracy_on(a_pred: np.ndarray, a_y: np.ndarray, a_mask: np.ndarray) -> float:
    return float((a_pred[a_mask] == a_y[a_mask]).mean()) if a_mask.any() else float("nan")


def summarize_folds(a_folds: list[dict]) -> dict:
    """分割ごとの精度を平均と標準偏差にまとめる."""
    counts = {"test_rows", "test_matches", "errors"} | {key for key in a_folds[0] if key.endswith("_rows")}
    summary = {}
    for key, value in a_folds[0].items():
        if key in ("test_index", "pred"):
            continue
        values = np.array([fold[key] for fold in a_folds])
        if key in counts:
            summary[key] = {"total": int(values.sum()), "folds": values.tolist()}
        else:
            #分割どうしは独立ではないので、標準偏差は不確かさの目安にとどまる(誤りの件数も併記する)
            summary[key] = {"mean": float(values.mean()), "sd": float(values.std(ddof=1)), "folds": values.tolist()}
    return summary


def per_class_recall(a_y: np.ndarray, a_pred: np.ndarray) -> dict:
    """戦術ごとの再現率(教師がその戦術を選んだ判断のうち、方策も同じ戦術を選んだ割合)."""
    recall = {}
    for index, name in enumerate(TACTICS):
        mask = a_y == index
        recall[name] = {"rows": int(mask.sum()), "recall": float((a_pred[mask] == index).mean()) if mask.any() else None}
    return recall


def accuracy_by_group(a_y: np.ndarray, a_pred: np.ndarray, a_labels: np.ndarray) -> dict:
    """相手ごとの精度."""
    return {
        str(label): {"rows": int((a_labels == label).sum()), "accuracy": float((a_pred[a_labels == label] == a_y[a_labels == label]).mean())}
        for label in sorted(set(a_labels))
    }


def print_summary(a_summary: dict, a_folds: int) -> None:
    def fmt(a_key: str) -> str:
        return f"{a_summary[a_key]['mean']:.1%} ± {a_summary[a_key]['sd']:.1%}"

    def rows(a_key: str) -> str:
        return f"{a_summary[a_key]['total']}行"

    print(f"\n=== 模倣精度(試合ごとに分けた {a_folds} 分割の交差検証。平均 ± 標準偏差) ===")
    print(f"  全判断({rows('test_rows')}、検証の試合数 {a_summary['test_matches']['folds']})")
    print(f"    方策(実行時と同じ選び方)       : {fmt('runtime')}(誤り {a_summary['errors']['total']}件)")
    print(f"    方策(有効マスクなし)           : {fmt('raw')}")
    print(f"    基準 最頻の戦術                 : {fmt('majority')}")
    print(f"    基準 有効な中で最頻の戦術       : {fmt('masked_majority')}")
    print(f"    基準 今のを続ける               : {fmt('continue')}")
    print(f"    基準 (有効マスク, 今の戦術)の表 : {fmt('mask_current_table')}")
    print("  絞り込み                   方策 / (有効マスク, 今の戦術)の表")
    labels = {
        "free": "ルールで決まらない判断",
        "switch": "教師が切り替えた判断",
        "voluntary_switch": "今のが選べるのに切り替えた",
        "in_mask": "教師の選択がマスク内",
    }
    for key, label in labels.items():
        print(f"    {label}({rows(key + '_rows')}): {fmt(key + '_runtime')} / {fmt(key + '_table')}")


def print_details(a_per_class: dict, a_per_opponent: dict, a_matrix: np.ndarray) -> None:
    print("\n=== 戦術ごとの再現率(交差検証の検証側を合わせたもの) ===")
    for name, item in a_per_class.items():
        recall = "-" if item["recall"] is None else f"{item['recall']:.1%}"
        print(f"  {name:<9} {recall:>6}({item['rows']}行)")
    if a_per_opponent:
        print("\n=== 相手ごとの精度 ===")
        for name, item in a_per_opponent.items():
            print(f"  {name:<13} {item['accuracy']:.1%}({item['rows']}行)")
    print("\n=== 混同行列(行=教師、列=方策) ===")
    print("          " + "".join(f"{name[:7]:>8}" for name in TACTICS))
    for name, row in zip(TACTICS, a_matrix):
        print(f"  {name:<8}" + "".join(f"{count:>8}" for count in row))


def write_policy(a_path: Path, a_teacher: str, a_features: list[str], a_weights: list, a_biases: list) -> None:
    """Unity が読む形で重みを書き出す."""
    #UnityのJsonUtilityは多次元配列を扱えないため、行優先(tactic t, feature f → t*観測の次元数+f)で平坦化する
    weights_flat = [w for row in a_weights for w in row]
    #学習が発散すると NaN が入り、JsonUtility が読めない
    if not np.isfinite(weights_flat).all() or not np.isfinite(a_biases).all():
        raise SystemExit("重みに NaN か無限大が含まれています。書き出しを中止しました")
    a_path.parent.mkdir(parents=True, exist_ok=True)
    a_path.write_text(json.dumps({
        "teacher": a_teacher,
        "features": a_features,
        "tactics": TACTICS,
        "weightsFlat": weights_flat,  # 長さ 戦術数*観測の次元数(今は 7*18=126), row-major
        "biases": a_biases,           # 長さ 7
    }, indent=2), encoding="utf-8")
    print(f"重みを書き出し: {a_path}")


def write_report(a_path: Path, a_report: dict) -> None:
    a_path.parent.mkdir(parents=True, exist_ok=True)
    a_path.write_text(json.dumps(a_report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"レポートを書き出し: {a_path}")


def expand_to_all_classes(a_model: LogisticRegression, a_n_features: int):
    """学習に出なかった戦術も含め、常に TACTICS 全7クラス分の (重み, バイアス) を返す.

    出現クラスが2種だけだと sklearn は係数を1行しか持たないため、
    出力インデックス=TACTICS順の7行に整える(欠けたクラスは強い負バイアスで実質選ばれない)。
    """
    weights = [[0.0] * a_n_features for _ in TACTICS]
    biases = [UNLEARNED_BIAS] * len(TACTICS)  # 未学習クラスは選ばれないように

    classes = list(a_model.classes_)
    if len(classes) == 2:
        #2クラスは coef_ が1行。クラス1が +、クラス0が - になる線形識別
        w = a_model.coef_[0].tolist()
        b = float(a_model.intercept_[0])
        c0, c1 = classes
        weights[c1], biases[c1] = w, b
        weights[c0], biases[c0] = [-v for v in w], -b
    else:
        for row, cls in enumerate(classes):
            weights[cls] = a_model.coef_[row].tolist()
            biases[cls] = float(a_model.intercept_[row])
    return weights, biases


if __name__ == "__main__":
    main()
