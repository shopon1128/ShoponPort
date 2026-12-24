"""戦術選択方策をCMA-ESで進化させ、教師を超える立ち回りを探す.

模倣学習で得た重みを起点(ウォームスタート)に、
方策の重みベクトル(126+7=133次元)をCMA-ESで最適化する。
適応度=その重みでLearned脳が自動対戦したときの勝率(v6 は4性格の均等平均)。

仕組み(既存のfile-bridgeを流用):
    1. 候補の重みを ml/bridge/tactic_policy.json に書く(Learned脳が毎試合読む)
    2. params.json を空valuesで書いて試行を起動(パラメータは変えず試合だけ回す。v6 は AI・相手・地形も指定する)
    3. Unityが自動対戦N試合 → result.json に勝率
    4. CMA-ESへ -勝率 を返す(cmaは最小化なので符号反転)… 繰り返し

事前準備(Unity):
    - OptionSetting: Optimize On Play = ON, Auto Battle Time Scale = 8
      (v5 までの追試モードは、Enemy Ai Type = Learned も必要)
    - Play(「OPT WAITING」表示)

使い方(v6。EnemyAIPro.md 23章の事前登録の設定が既定値):
    ml/.venv/bin/python ml/evolve_policy.py --fresh       # 最初の5世代(起点の評価を含む)
    ml/.venv/bin/python ml/evolve_policy.py               # Unity を再起動して、続きの5世代(合計30世代で止まる)
    1候補を4性格×16試合で評価する。相手と AI は試行ごとに指定するので、OptionSetting は Optimize On Play だけ ON にする

評価のぶれの試験(v6 段階4の後。1評価の試合数を決める):
    ml/.venv/bin/python ml/evolve_policy.py --noise-test --matches-per-bot 8 --max-evals 36
    事前準備: OptionSetting の Optimize On Play を ON。自動対戦ではボットが必ず有効になる(AutoBattleRunner)ので、
    Use Player Bot(手動の試合をボットで観戦する設定)は関係ない。
    相手の性格と AI は試行ごとに指定するので、Enemy Ai Type・Player Bot Type の設定には左右されない。
    分けて回すときは、Python が止まってから Unity の Play を止めて再起動し、同じコマンドで続きを回す
"""

import argparse
import json
import math
import os
import pickle
import time
from datetime import datetime
from pathlib import Path

import cma
import numpy as np
from scipy.stats import spearmanr

from optimize import (
    PARAMS_PATH,
    RESULT_PATH,
    SOURCE_NOISE_TEST,
    SOURCE_OPTIMIZE,
    SOURCE_SELECT,
    SOURCE_VALIDATE,
    wait_for_result,
    write_params,
)

POLICY_PATH = Path(__file__).parent / "bridge" / "tactic_policy.json"
BEST_PATH = Path(__file__).parent / "tactic_policy_best.json"
#OOMでUnityが落ちても続きから再開できるよう、CMA-ESの状態を毎世代ここへ保存する
CHECKPOINT_PATH = Path(__file__).parent / "cma_checkpoint.pkl"
#全評価の履歴。最後に上位を複数追試して真のベストを選ぶ(勝者の呪い対策)。
#v6 は正本をチェックポイントに持ち、保存のたびにここへ書き直す(追記と保存の間に落ちると、行が重複したため)
HISTORY_PATH = Path(__file__).parent / "evolve_history.jsonl"
#世代ごとの CMA-ES の分布の中心と幅(v6。選抜で「最後の分布の中心」を候補にするため。EnemyAIPro.md 23章)
GENERATIONS_PATH = Path(__file__).parent / "evolve_generations.jsonl"

N_FEATURES = 18
N_TACTICS = 7
N_WEIGHTS = N_FEATURES * N_TACTICS  # 126
DIM = N_WEIGHTS + N_TACTICS  # 133(重み126 + バイアス7)

# 進化評価の試行ID帯(Optuna=0〜, 追試=20000〜, A/B=30000〜 と衝突しない)
EVOLVE_TRIAL_BASE = 50000

DEDUP_DECIMALS = 6  # 上位候補の重複判定で重みを丸める桁数(浮動小数の表記ゆれだけを同一視する)

# v6 の進化に使う相手(初心者を除く4性格。v6Plan 8.2)。1候補にこの4性格を同じ数ずつ当てる
EVOLVE_BOTS = ("bot_standard", "bot_rusher", "bot_camper", "bot_slippery")
# 評価は試行ごとに AI を指定する(OptionSetting の Enemy Ai Type の設定し忘れで別の AI を測らないように)
LEARNED_AI = "learned"

# v6 の進化の設定(EnemyAIPro.md 23章の事前登録。2026-10-22)
V6_SIGMA = 3.0  # 0.5 では候補が起点とほぼ同じ判断しかしなかった(v6Plan 8.5c)
V6_POPSIZE = 18  # 133次元での CMA-ES の既定の集団サイズ
V6_MATCHES_PER_BOT = 16  # 1評価64試合。評価のぶれの試験で決めた
V6_GENERATIONS = 30  # 18 × 30 = 540評価(v5 と同じ評価回数)
V6_CHUNK_GENERATIONS = 5  # 1回の実行で進める世代数の既定(約5時間。間に Unity を再起動する)
EVOLVE_SEED_BASE = 1_000_001  # 進化の地形シードの区画(第 g 世代は +64g から)
EVOLVE_CMA_SEED = 42

# v6 の選抜(段階7。EnemyAIPro.md 23章の事前登録)
SELECT_TOP = 8  # 適応度の上位この数。境界と同点の候補は全員入れる(7章 B-1)
SELECT_MATCHES_PER_BOT = 50  # 1候補 4性格×50 = 200試合で測り直す
SELECT_SEED_BASE = 2_000_001  # 追試の地形区画(2,000,001〜2,000,200。全候補で同じ並び)
SELECT_TRIAL_BASE = EVOLVE_TRIAL_BASE + 400000  # 評価のぶれの試験(+600000〜)・追試(+700000〜)などと重ならない
SELECTION_PATH = Path(__file__).parent / "selection_v6.json"
V6_POLICY_PATH = Path(__file__).parent / "tactic_policy_v6.json"  # 選抜のルールの1位の重み(v6 は作者が決める。v6Plan 8.5f)
POLICIES_DIR = Path(__file__).parent / "bridge" / "policies"  # Learned AI が名前で読む候補の重み(Unity の TacticPolicy と同じ場所)
FITNESS_DECIMALS = 9  # 同点の判定で適応度を丸める桁数(64試合の勝率は 1/64 刻みなので、表記ゆれだけを同一視する)

# 評価のぶれを測る試験(v6Plan 8.5c「段階4の後に入れる試験」)
#試験の記録は探索の幅(sigma)ごとに別のファイル(幅を変えて試験し直すため。2026-10-22)
NOISE_TEST_DIR = Path(__file__).parent
NOISE_TEST_PATTERN = "noise_test_sigma*.json"
NOISE_TRIAL_BASE = EVOLVE_TRIAL_BASE + 600000  # 追試(+700000〜)などの帯と重ならない
NOISE_SEED_BASE = 600001  # 基準線・段階4b・進化・追試・最後の評価の地形シードの区画と重ならない
NOISE_REPEATS = 2  # 同じ候補を何回評価するか
# 候補の数。第1世代(既定の集団サイズ18)の2世代分。18候補では見積もる試合数の幅が広すぎた(模擬で、正解19試合に対し10〜90%が6〜68)
NOISE_CANDIDATES = 36
NOISE_CMA_SEED = 42  # 候補を作る CMA-ES の乱数(再現できるように固定)
TARGET_RELIABILITY = 0.5  # 1評価の試合数は、この信頼度に届く最小の数にする(2026-10-21 決定)
# 1性格あたりの試合数の選択肢。20 は 540 評価で約41時間で、これより多いと評価の回数を減らす相談になる
MATCH_CHOICES = (8, 12, 16, 20)
BOOTSTRAP_SAMPLES = 10000  # 必要な試合数の区間を出すときの、候補の選び直しの回数
BOOTSTRAP_SEED = 7  # 区間を出す乱数(再現できるように固定。候補を作る乱数とは別にする)
EVOLVE_EVALS = 540  # 進化の評価回数の案(v5 と同じ。v6Plan 8.5)。所要時間の見積もりに使う
SEC_PER_HOUR = 3600


def load_base() -> tuple[np.ndarray, dict]:
    """模倣学習の方策を起点ベクトルとして読み込む(メタ情報も保持)."""
    meta = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    x0 = np.array(list(meta["weightsFlat"]) + list(meta["biases"]), dtype=np.float64)
    if x0.size != DIM:
        raise SystemExit(f"次元不一致: {x0.size} != {DIM}。tactic_policy.jsonを確認")
    return x0, meta


def write_policy(a_vec: np.ndarray, a_meta: dict) -> None:
    """重みベクトルを Unity(Learned脳)が読む形式で書き出す(アトミック)."""
    payload = dict(a_meta)
    payload["weightsFlat"] = a_vec[:N_WEIGHTS].tolist()
    payload["biases"] = a_vec[N_WEIGHTS:].tolist()
    tmp = POLICY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, POLICY_PATH)


def evaluate(
    a_vec: np.ndarray, a_meta: dict, a_trial: int, a_matches: int, a_timeout: float, a_source: str
) -> float:
    """候補の重みで自動対戦し、敵(Learned脳)の勝率を返す.

    a_source は battle_data.csv の source 列(探索なら SOURCE_OPTIMIZE、追試なら SOURCE_VALIDATE)。
    """
    write_policy(a_vec, a_meta)
    #空valuesの試行=パラメータは変えず試合だけ回す(方策はtactic_policy.jsonで効く)
    write_params(a_trial, {}, a_matches, source=a_source)
    result = wait_for_result(a_trial, a_timeout)
    return float(result["enemy_win_rate"])


def evaluate_personalities(
    a_vec: np.ndarray,
    a_meta: dict,
    a_trial_base: int,
    a_matches_per_bot: int,
    a_map_seed: int,
    a_timeout: float,
    a_source: str,
) -> dict:
    """候補の重みを4性格に同じ試合数ずつ当てて評価する(v6).

    適応度は4性格の勝率の均等平均(最低値はノイズで低めに偏るので選抜で見る。v6Plan 8.5)。
    性格ごとに1試行で、試行番号は a_trial_base から、地形は a_map_seed から性格ごとに試合数ずつずらす。
    同じ a_map_seed を渡した候補どうしは、同じ性格・同じ地形の並びで戦う。
    戻り値: {"fitness": 均等平均, "by_bot": {性格: [勝ち数, 試合数]}, "draws_by_bot": {性格: 引き分け数}}
    (引き分けは分母に入る=敵の負け扱い。Unity の result.json と同じ)
    """
    write_policy(a_vec, a_meta)
    by_bot, draws_by_bot = {}, {}
    for index, bot in enumerate(EVOLVE_BOTS):
        trial = a_trial_base + index
        write_params(trial, {}, a_matches_per_bot, LEARNED_AI, source=a_source,
                     map_seed=a_map_seed + index * a_matches_per_bot, bot_type=bot)
        result = wait_for_result(trial, a_timeout)
        by_bot[bot] = [int(result["enemy_wins"]), int(result["matches"])]
        draws_by_bot[bot] = int(result.get("draws", 0))
    fitness = float(np.mean([wins / matches for wins, matches in by_bot.values()]))
    return {"fitness": fitness, "by_bot": by_bot, "draws_by_bot": draws_by_bot}


def save_best(a_vec: np.ndarray, a_meta: dict, a_win_rate: float) -> None:
    #win_rate は探索時の数字(v6 は4性格の均等平均の適応度)。v5 までの追試モードがこの名前で読む
    tmp = BEST_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({**a_meta,
        "weightsFlat": a_vec[:N_WEIGHTS].tolist(),
        "biases": a_vec[N_WEIGHTS:].tolist(),
        "win_rate": a_win_rate}), encoding="utf-8")
    os.replace(tmp, BEST_PATH)


def save_checkpoint(a_state: dict) -> None:
    tmp = CHECKPOINT_PATH.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        pickle.dump(a_state, f)
    os.replace(tmp, CHECKPOINT_PATH)


def validate_best(a_matches: int, a_timeout: float) -> None:
    """保存済みのベスト方策を多試合で追試する(n=15の上振れを見抜くため)."""
    if not BEST_PATH.exists():
        raise SystemExit("tactic_policy_best.json がありません。先に進化を実行してください")
    meta = json.loads(BEST_PATH.read_text(encoding="utf-8"))
    vec = np.array(list(meta["weightsFlat"]) + list(meta["biases"]), dtype=np.float64)
    RESULT_PATH.unlink(missing_ok=True)
    print(f"ベスト方策(探索時 {meta.get('win_rate', 0):.0%})を{a_matches}試合で追試中...")
    wr = evaluate(vec, meta, EVOLVE_TRIAL_BASE + 900000, a_matches, a_timeout, SOURCE_VALIDATE)
    print(f"追試勝率: {wr:.0%}  (Champ通算 約72% が基準)")


def revalidate_top(a_top: int, a_matches: int, a_timeout: float) -> None:
    """履歴の上位K候補を多試合で追試し直し、真のベストを選ぶ(選抜と評価の分離)."""
    if not HISTORY_PATH.exists():
        raise SystemExit("evolve_history.jsonl がありません。進化を実行してから使ってください")
    meta = json.loads(BEST_PATH.read_text(encoding="utf-8"))  # features/tactics/teacherを流用
    records = [json.loads(line) for line in HISTORY_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    #探索時の勝率が高い順に上位K件(重複重みは除く)
    seen, candidates = set(), []
    for rec in sorted(records, key=lambda r: r["win_rate"], reverse=True):
        #重複判定は重みとバイアスの全体で行う(以前は先頭5個の合計で、別の重みが同じキーになって候補から漏れていた)
        key = tuple(np.round(rec["weightsFlat"] + rec["biases"], DEDUP_DECIMALS))
        if key in seen:
            continue
        seen.add(key)
        candidates.append(rec)
        if len(candidates) >= a_top:
            break

    RESULT_PATH.unlink(missing_ok=True)
    results = []
    for i, rec in enumerate(candidates):
        vec = np.array(rec["weightsFlat"] + rec["biases"], dtype=np.float64)
        wr = evaluate(vec, meta, EVOLVE_TRIAL_BASE + 800000 + i, a_matches, a_timeout, SOURCE_VALIDATE)
        results.append((rec["trial"], rec["win_rate"], wr, vec))
        print(f"  trial#{rec['trial']} 探索時 {rec['win_rate']:.0%} → 追試 {wr:.0%}")

    results.sort(key=lambda r: r[2], reverse=True)
    print("\n=== 追試ランキング(この数字で選ぶ) ===")
    for trial, screened, validated, _ in results:
        print(f"  trial#{trial}  探索時 {screened:.0%} → 追試 {validated:.0%}")
    #追試1位を最終ベストとして保存し直す
    best = results[0]
    save_best(best[3], meta, best[2])
    print(f"\n追試1位(追試{best[2]:.0%})を {BEST_PATH} に保存しました")


FINAL_PATH = Path(__file__).parent / "final_validation.json"


def final_validate(a_trials: list[int], a_matches: int, a_sets: int, a_timeout: float) -> None:
    """指定した候補を「1セットa_matches試合 × a_setsセット」でがっつり追試する.

    セットごとに結果を保存し、再実行で未完了セットの続きから再開する(OOMを跨げる)。
    """
    meta = json.loads(BEST_PATH.read_text(encoding="utf-8"))  # features/tactics/teacherを流用
    history = {r["trial"]: r for r in
               (json.loads(l) for l in HISTORY_PATH.read_text(encoding="utf-8").splitlines() if l.strip())}
    for t in a_trials:
        if t not in history:
            raise SystemExit(f"trial#{t} が履歴に見つかりません。番号を確認してください")

    #これまでの進捗(候補ごとのセット別勝利数)。再開時はここから続ける
    state = json.loads(FINAL_PATH.read_text(encoding="utf-8")) if FINAL_PATH.exists() else {}

    for t in a_trials:
        key = str(t)
        state.setdefault(key, {"sets": []})  # sets: [[wins, matches], ...]
        vec = np.array(history[t]["weightsFlat"] + history[t]["biases"], dtype=np.float64)
        while len(state[key]["sets"]) < a_sets:
            set_no = len(state[key]["sets"]) + 1
            RESULT_PATH.unlink(missing_ok=True)
            write_policy(vec, meta)
            trial_id = EVOLVE_TRIAL_BASE + 700000 + t % 1000 * 10 + set_no
            write_params(trial_id, {}, a_matches, source=SOURCE_VALIDATE)
            result = wait_for_result(trial_id, a_timeout)
            wins = int(result["enemy_wins"])
            state[key]["sets"].append([wins, int(result["matches"])])
            FINAL_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")
            print(f"trial#{t} セット{set_no}/{a_sets}: {wins}/{result['matches']} ({wins / result['matches']:.0%})")

    print("\n=== 最終追試ランキング(累計) ===")
    ranked = []
    for t in a_trials:
        sets = state[str(t)]["sets"]
        wins = sum(s[0] for s in sets)
        total = sum(s[1] for s in sets)
        ci = 1.96 * (wins / total * (1 - wins / total) / total) ** 0.5 if total else 0
        ranked.append((t, wins, total, ci))
    for t, wins, total, ci in sorted(ranked, key=lambda r: r[1] / r[2], reverse=True):
        sets_str = " ".join(f"{s[0]}/{s[1]}" for s in state[str(t)]["sets"])
        print(f"  trial#{t}: 累計 {wins}/{total} ({wins / total:.0%} ±{ci:.0%})   セット[{sets_str}]")
    print("\n基準: Champ通算 約72%。有意に上回る候補があればv4昇格の検討へ")


def run_noise_test(a_matches_per_bot: int, a_sigma: float, a_timeout: float, a_max_evals: int) -> None:
    """同じ候補を2回評価し、評価のぶれの大きさから1評価の試合数を決める(v6Plan 8.5c).

    候補は、模倣した方策(bridge の重み)を起点に、進化と同じ初期の探索幅で作る CMA-ES の第1世代。
    2回の評価は別の地形の区画で行う(同じ地形で2回測ると、地形を固定したときのぶれしか測れない)。
    1回の評価の中では、全候補が同じ性格・同じ地形の並びで戦う。
    評価のたびに noise_test_path(a_sigma) へ保存し、再実行で続きから再開する。
    a_max_evals > 0 なら、この実行ではその回数だけ評価して止まる(Unity の再起動を挟んで分けて回すため)。
    評価中は bridge の重みを候補で上書きするので、終わったら(途中で止まっても)起点の重みに戻す。
    """
    config = {"matches_per_bot": a_matches_per_bot, "sigma": a_sigma, "seed_base": NOISE_SEED_BASE,
              "repeats": NOISE_REPEATS, "candidates": NOISE_CANDIDATES, "cma_seed": NOISE_CMA_SEED,
              "bots": list(EVOLVE_BOTS)}
    path = noise_test_path(a_sigma)
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        if state["config"] != config:
            raise SystemExit(f"{path.name} の設定が今回と違います: 記録 {state['config']} / 今回 {config}")
        #再開時の bridge には途中の候補が入っているかもしれないので、起点は記録から取る
        x0, meta = np.array(state["x0"]), state["meta"]
        ensure_bridge_is_from_noise_test(state)
        print(f"続きから再開: {len(state['evaluations'])} / {len(state['candidates']) * NOISE_REPEATS} 評価済み")
    else:
        x0, meta = load_base()
        es = cma.CMAEvolutionStrategy(x0.tolist(), a_sigma, {"seed": NOISE_CMA_SEED})
        #集団サイズより多く引いても、どれも第1世代と同じ分布(起点のまわりの正規分布)から出る
        candidates = [np.asarray(c).tolist() for c in es.ask(NOISE_CANDIDATES)]
        state = {"config": config, "x0": x0.tolist(), "meta": meta, "candidates": candidates,
                 "evaluations": [], "attempts": 0}
        save_noise_test(state)

    done = {(e["candidate"], e["rep"]) for e in state["evaluations"]}
    evaluated_now = 0
    #result.json は消さない。消すと、params.json に残っている前の試行を Unity がもう一度始めてしまう
    #(2026-10-22 に段階4b の最後の試行が、候補の重みで20試合やり直された)。試行番号は毎回新しいので、古い結果を取り違えない
    try:
        for cand_index, rep in noise_test_schedule(len(state["candidates"])):
            if (cand_index, rep) in done:
                continue
            if 0 < a_max_evals <= evaluated_now:
                break
            #試行番号は評価を始めるたびに新しくする。やり直しで同じ番号を送ると、止める前から Unity で
            #走っていた同じ番号の試行(途中で重みが起点に戻ったもの)の結果を、やり直しの結果として受け取りうる
            trial_base = NOISE_TRIAL_BASE + state["attempts"] * len(EVOLVE_BOTS)
            state["attempts"] += 1
            save_noise_test(state)
            map_seed = NOISE_SEED_BASE + rep * len(EVOLVE_BOTS) * a_matches_per_bot
            started = time.time()
            result = evaluate_personalities(np.asarray(state["candidates"][cand_index]), meta, trial_base,
                                            a_matches_per_bot, map_seed, a_timeout, SOURCE_NOISE_TEST)
            state["evaluations"].append({"candidate": cand_index, "rep": rep, "map_seed": map_seed,
                                         "trial_base": trial_base, "seconds": time.time() - started, **result})
            save_noise_test(state)
            evaluated_now += 1
            print(f"候補{cand_index + 1:2d} 回{rep + 1}: 適応度 {result['fitness']:.1%} "
                  f"({' '.join(f'{w}/{m}' for w, m in result['by_bot'].values())})")
    finally:
        write_policy(x0, meta)
        print(f"bridge の重みを起点(模倣した方策)に戻しました: {POLICY_PATH}")

    total = len(state["candidates"]) * NOISE_REPEATS
    if len(state["evaluations"]) < total:
        print(f"\n{len(state['evaluations'])} / {total} 評価まで済みました。Unity を再起動してから、同じコマンドで続きを回してください")
        return
    analysis = analyze_noise_test(state)
    state["analysis"] = analysis
    save_noise_test(state)


def noise_test_schedule(a_n_candidates: int) -> list[tuple[int, int]]:
    """評価の順番: 1周目に全候補の「先に測る回」、2周目に残りの回を候補の逆順で測る.

    --max-evals で2つに分けて間に Unity を再起動すると、再起動の前後のずれは「2回の差」に入る
    (ぶれを大きめに見積もる安全側)。候補ごとに2回続けて測ると、ずれが候補間の差に見えて、真の差を大きく見積もる。
    先に測る回は候補の偶奇で入れ替え、時間とともに変わる要因が片方の回にだけ乗らないようにする。
    """
    first_rep = [cand % NOISE_REPEATS for cand in range(a_n_candidates)]
    first_pass = [(cand, first_rep[cand]) for cand in range(a_n_candidates)]
    second_pass = [(cand, 1 - first_rep[cand]) for cand in reversed(range(a_n_candidates))]
    return first_pass + second_pass


def ensure_bridge_is_from_noise_test(a_state: dict) -> None:
    """再開の前に、bridge の重みがこの試験の起点か候補のどれかであることを確かめる.

    違えば、試験の途中でほかの作業(模倣の学習のやり直しなど)が bridge を書き換えている。
    そのまま再開すると、終了時に古い起点で上書きしてしまうので止める。
    """
    if not POLICY_PATH.exists():
        return
    current = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    vec = list(current["weightsFlat"]) + list(current["biases"])
    if not any(np.allclose(vec, known) for known in [a_state["x0"], *a_state["candidates"]]):
        raise SystemExit(f"bridge の重みが、この試験の起点とも候補とも違います: {POLICY_PATH}\n"
                         f"試験の途中で書き換えられた可能性があります。"
                         f"{noise_test_path(a_state['config']['sigma']).name} の扱いを決めてから再開してください")


def ensure_no_unfinished_noise_test() -> None:
    """試験が終わっていないなら止める(bridge に候補の重みが残っているかもしれず、起点として読むと取り違える)."""
    for path in sorted(NOISE_TEST_DIR.glob(NOISE_TEST_PATTERN)):
        if "analysis" not in json.loads(path.read_text(encoding="utf-8")):
            raise SystemExit(f"評価のぶれの試験が終わっていません({path.name})。先に --noise-test で最後まで回してください")


def noise_test_path(a_sigma: float) -> Path:
    return NOISE_TEST_DIR / NOISE_TEST_PATTERN.replace("*", f"{a_sigma:g}")


def save_noise_test(a_state: dict) -> None:
    path = noise_test_path(a_state["config"]["sigma"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(a_state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def analyze_noise_test(a_state: dict) -> dict:
    """評価のぶれと候補間の本当の差から、目標の信頼度に届く1評価の試合数を見積もる(v6Plan 8.5c).

    判定に使う推定(2026-10-21 決定): 1性格 m 試合で評価したときの信頼度 = 真の分散 / (真の分散 + 1試合あたりのぶれ / m)。
    - 真の分散 = 候補ごとの2回平均の適応度の、候補間の分散 − ぶれの分散 / 2
    - 1試合あたりのぶれは、二項分布から計算した値と、2回の差から測った値の大きい方(ぶれを小さく見積もらないように)
    模擬では、2回の相関から Spearman-Brown の式で見積もるより幅が狭かった。相関は参考として併記する。
    区間は候補を選び直すブートストラップで出す。
    """
    n_cand = len(a_state["candidates"])
    matches_per_bot = a_state["config"]["matches_per_bot"]
    fitness = np.full((n_cand, NOISE_REPEATS), np.nan)
    wins = np.full((n_cand, NOISE_REPEATS, len(EVOLVE_BOTS)), np.nan)
    for e in a_state["evaluations"]:
        fitness[e["candidate"], e["rep"]] = e["fitness"]
        wins[e["candidate"], e["rep"]] = [e["by_bot"][bot][0] for bot in EVOLVE_BOTS]
    if np.isnan(fitness).any():
        raise SystemExit("未評価の候補があります。もう一度 --noise-test を実行して続きを回してください")

    estimate = estimate_noise(fitness, wins, matches_per_bot)
    needed = needed_matches_per_bot(estimate["true_var"], estimate["unit_var"])
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    boot_needed = []
    for _ in range(BOOTSTRAP_SAMPLES):
        pick = rng.integers(0, n_cand, n_cand)
        boot = estimate_noise(fitness[pick], wins[pick], matches_per_bot)
        #届く見込みが立たない(真の分散が0以下)ときは無限大として区間に入れる
        value = needed_matches_per_bot(boot["true_var"], boot["unit_var"])
        boot_needed.append(math.inf if value is None else value)
    #無限大どうしの補間で nan にならないよう、補間せずに実際の値を取る
    needed_ci = [float(v) for v in np.percentile(boot_needed, [2.5, 97.5], method="nearest")]

    first, second = fitness[:, 0], fitness[:, 1]
    pearson = float(np.corrcoef(first, second)[0, 1])
    total_matches = sum(m for e in a_state["evaluations"] for _, m in e["by_bot"].values())
    sec_per_match = sum(e["seconds"] for e in a_state["evaluations"]) / total_matches
    choice = next((m for m in MATCH_CHOICES if needed is not None and m >= needed), None)
    analysis = {
        "fitness": fitness.tolist(),
        **estimate,
        "between_candidate_sd": max(estimate["true_var"], 0.0) ** 0.5,
        "target_reliability": TARGET_RELIABILITY,
        "required_matches_per_bot": needed,
        "required_matches_per_bot_bootstrap_95": needed_ci,
        "reliability_by_choice": {m: reliability_at(estimate["true_var"], estimate["unit_var"], m) for m in MATCH_CHOICES},
        "choice_matches_per_bot": choice,
        "pearson": pearson,
        "spearman": float(spearmanr(first, second).statistic),
        "sec_per_match": sec_per_match,
    }

    print(f"\n=== 評価のぶれの試験({n_cand}候補 × {NOISE_REPEATS}回、1評価 {len(EVOLVE_BOTS)}性格×{matches_per_bot}試合) ===")
    #全試合が勝ちか負けだと二項分布のぶれが0になるので、そのときは比を出さない
    ratio = (f"比 {estimate['empirical_unit_var'] / estimate['binomial_unit_var']:.2f}。"
             if estimate["binomial_unit_var"] > 0 else "")
    print(f"  1試合あたりのぶれ(分散): 二項分布 {estimate['binomial_unit_var']:.4f} / 2回の差から {estimate['empirical_unit_var']:.4f}"
          f"({ratio}大きい方を使う)")
    print(f"  候補間の本当の差の見積もり(標準偏差): {analysis['between_candidate_sd']:.1%}")
    print(f"  参考: 2回の相関 r = {pearson:.2f} / 順位相関 {analysis['spearman']:.2f}")
    for m, rel in analysis["reliability_by_choice"].items():
        hours = EVOLVE_EVALS * len(EVOLVE_BOTS) * m * sec_per_match / SEC_PER_HOUR
        print(f"  1性格 {m:2d} 試合: 信頼度 {rel:.2f} / {EVOLVE_EVALS} 評価で約 {hours:.0f} 時間")
    if needed is None:
        print(f"  候補間の本当の差が見えないので、試合数を増やしても信頼度 {TARGET_RELIABILITY} に届く見込みが立たない")
    else:
        ci_text = " 〜 ".join("届かない" if math.isinf(v) else f"{v:.0f}" for v in needed_ci)
        print(f"  信頼度 {TARGET_RELIABILITY} に届く試合数: 1性格 {needed} 試合(ブートストラップ95% {ci_text})")
        print(f"  → 選ぶ試合数: {choice if choice else f'{MATCH_CHOICES[-1]} でも届かない(評価の回数を減らす案と合わせて相談)'}")
    print(f"  (1試合 {sec_per_match:.1f} 秒はこの試験の実測)")
    return analysis


def estimate_noise(a_fitness: np.ndarray, a_wins: np.ndarray, a_matches_per_bot: int) -> dict:
    """評価のぶれ(1性格1試合あたりの分散)と、候補間の本当の差の分散を見積もる.

    a_fitness は [候補, 回]、a_wins は [候補, 回, 性格]。
    適応度は4性格の勝率の平均なので、1性格 m 試合の評価のぶれの分散は (1試合あたりの分散) / m になる。
    """
    n_cand, n_rep = a_fitness.shape
    win_rate_by_bot = a_wins.sum(axis=(0, 1)) / (n_cand * n_rep * a_matches_per_bot)
    binomial_unit = float(np.mean(win_rate_by_bot * (1 - win_rate_by_bot)) / len(EVOLVE_BOTS))
    #2回の差の分散の半分が、評価1回のぶれの分散(試合の展開のぶれや、候補と地形の相性も含む)。
    #回ごとの地形の違いで全候補が同じだけずれる分は、候補の順位に効かないので、平均を引いて除く
    empirical_unit = float(np.var(a_fitness[:, 0] - a_fitness[:, 1], ddof=1) / 2 * a_matches_per_bot)
    unit = max(binomial_unit, empirical_unit)
    true_var = float(np.var(a_fitness.mean(axis=1), ddof=1) - unit / (a_matches_per_bot * n_rep))
    return {"binomial_unit_var": binomial_unit, "empirical_unit_var": empirical_unit,
            "unit_var": unit, "true_var": true_var}


def reliability_at(a_true_var: float, a_unit_var: float, a_matches_per_bot: int) -> float:
    """1性格 a_matches_per_bot 試合で評価したときの信頼度(真の差の分散 / 評価の分散)."""
    if a_true_var <= 0:
        return 0.0
    return a_true_var / (a_true_var + a_unit_var / a_matches_per_bot)


def needed_matches_per_bot(a_true_var: float, a_unit_var: float) -> int | None:
    """TARGET_RELIABILITY に届く1性格あたりの最小の試合数(真の差が見えなければ None)."""
    if a_true_var <= 0:
        return None
    return max(1, math.ceil(TARGET_RELIABILITY * a_unit_var / ((1 - TARGET_RELIABILITY) * a_true_var)))


def ensure_no_previous_run_files() -> None:
    """新しい進化を始める前に、前回の実行の履歴・最終追試の記録が残っていないか確かめる(残っていれば止める).

    履歴は追記式で、最終追試の記録は試行番号をキーに再開する。試行番号は実行ごとに EVOLVE_TRIAL_BASE から
    振り直すので、前回のファイルが残ったまま始めると、別の実行の記録が同じ番号で混ざる(v4とv5で実際に重なった)。
    """
    #チェックポイントが残ったまま始め直すと試行番号を振り直してしまい、ベストのファイルは前回の版を上書きする
    leftovers = [p for p in (HISTORY_PATH, FINAL_PATH, GENERATIONS_PATH, CHECKPOINT_PATH, BEST_PATH) if p.exists()]
    if leftovers:
        names = ", ".join(p.name for p in leftovers)
        raise SystemExit(
            f"前回の実行の記録が残っています: {names}\n"
            "新しい進化を始めるなら、先に改名してアーカイブしてください(例: evolve_history_v5.jsonl)"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="戦術選択方策のCMA-ES進化")
    parser.add_argument("--generations", type=int, default=V6_CHUNK_GENERATIONS,
                        help=f"この実行で進める世代数(合計は {V6_GENERATIONS} 世代で止まる)")
    parser.add_argument("--matches", type=int, default=15, help="v5 までの追試モードの、1評価あたりの試合数")
    parser.add_argument("--sigma", type=float, default=V6_SIGMA, help="初期ステップ幅")
    parser.add_argument("--popsize", type=int, default=V6_POPSIZE, help="集団サイズ")
    parser.add_argument("--timeout", type=float, default=1800.0, help="1評価の結果待ち上限秒")
    #次の3つは v5 までの形式(相手1種類・履歴の win_rate)。v6 の履歴には使えず、v6 の選抜は段階7で別に用意する
    parser.add_argument("--validate-best", action="store_true", help="(v5 まで)保存済みベストを多試合で追試して終了")
    parser.add_argument("--revalidate-top", type=int, default=0, help="(v5 まで)履歴の上位K候補を多試合で追試して終了")
    parser.add_argument("--final-trials", type=int, nargs="+", help="(v5 まで)指定候補をセット分割でがっつり追試(再開可)")
    parser.add_argument("--sets", type=int, default=4, help="--final-trialsの1候補あたりのセット数")
    parser.add_argument("--fresh", action="store_true", help="チェックポイントを無視して最初からやり直す(前回の履歴が残っていれば止まる)")
    parser.add_argument("--noise-test", action="store_true",
                        help="評価のぶれの試験: 第1世代の候補を4性格で2回ずつ評価して終了(再実行で続きから)")
    parser.add_argument("--matches-per-bot", type=int, default=V6_MATCHES_PER_BOT,
                        help="4性格で評価するときの、1性格あたりの試合数")
    parser.add_argument("--select", action="store_true",
                        help="v6 の選抜(段階7): 上位候補と分布の中心を4性格×50試合で測り直して v6 を選ぶ(再実行で続きから)")
    parser.add_argument("--export-policies", type=int, nargs="+",
                        help="選抜の候補の重みを ml/bridge/policies/<試行番号>.json へ書き出す(決戦・対人で名前で選ぶため)")
    parser.add_argument("--max-evals", type=int, default=0,
                        help="--noise-test でこの実行に回す評価の数(0=最後まで)。Unity の再起動を挟んで分けるため")
    args = parser.parse_args()

    if args.noise_test:
        run_noise_test(args.matches_per_bot, args.sigma, args.timeout, args.max_evals)
        return
    if args.select:
        run_selection(args.timeout)
        return
    if args.export_policies:
        export_policies(args.export_policies)
        return
    if args.validate_best:
        validate_best(args.matches, args.timeout)
        return
    if args.revalidate_top > 0:
        revalidate_top(args.revalidate_top, args.matches, args.timeout)
        return
    if args.final_trials:
        final_validate(args.final_trials, args.matches, args.sets, args.timeout)
        return

    run_evolution(args.generations, args.sigma, args.popsize, args.matches_per_bot, args.timeout, args.fresh)


def run_evolution(
    a_generations: int, a_sigma: float, a_popsize: int, a_matches_per_bot: int, a_timeout: float, a_fresh: bool
) -> None:
    """v6 の進化(EnemyAIPro.md 23章の事前登録どおり).

    1候補を4性格×a_matches_per_bot試合で評価し、均等平均を適応度にする。同じ世代の候補は同じ地形で戦う。
    この呼び出しでは a_generations 世代だけ進め(Unity の再起動を挟んで分けて回すため)、合計は V6_GENERATIONS で止める。
    評価のたびにチェックポイントを保存し、世代の途中で止まっても、評価済みの候補はやり直さない。
    評価中は bridge の重みを候補で上書きするので、終わったら(途中で止まっても)起点に戻す。
    """
    config = {"sigma": a_sigma, "popsize": a_popsize, "matches_per_bot": a_matches_per_bot,
              "seed_base": EVOLVE_SEED_BASE, "bots": list(EVOLVE_BOTS), "cma_seed": EVOLVE_CMA_SEED}
    if CHECKPOINT_PATH.exists() and not a_fresh:
        state = pickle.loads(CHECKPOINT_PATH.read_bytes())
        if state.get("config") != config:
            raise SystemExit(f"チェックポイントの設定が今回と違います: 記録 {state.get('config')} / 今回 {config}")
        ensure_bridge_is_from_evolution(state)
        print(f"チェックポイントから再開: {state['generation']}世代完了済み")
    else:
        if (a_sigma, a_popsize, a_matches_per_bot) != (V6_SIGMA, V6_POPSIZE, V6_MATCHES_PER_BOT):
            raise SystemExit(f"事前登録の設定(sigma {V6_SIGMA}・集団 {V6_POPSIZE}・1性格 {V6_MATCHES_PER_BOT} 試合)と違います。"
                             "変えるなら、先に EnemyAIPro.md 23章へ理由を追記してから定数を変えてください")
        ensure_no_previous_run_files()
        ensure_no_unfinished_noise_test()
        x0, meta = load_base()
        ensure_start_matches_noise_tests(x0)
        es = cma.CMAEvolutionStrategy(x0.tolist(), a_sigma, {"seed": EVOLVE_CMA_SEED, "popsize": a_popsize})
        state = {"config": config, "es": es, "meta": meta, "x0": x0.tolist(), "start_fitness": None,
                 "best_fitness": -1.0, "best_vec": x0.tolist(), "attempts": 0, "generation": 0, "pending": None,
                 "records": [], "generations": [{"generation": 0, "mean": x0.tolist(), "sigma": a_sigma}]}
        persist_evolution(state)

    x0, meta, es = np.array(state["x0"]), state["meta"], state["es"]
    target = min(state["generation"] + a_generations, V6_GENERATIONS)
    #result.json は消さない(消すと params.json に残った前の試行を Unity がやり直す。C20)
    try:
        if state["start_fitness"] is None:
            #起点も同じ条件で1回評価しておく(世代0。進化の伸びを見る目安で、選抜の候補にはしない)
            fitness = evaluate_and_record(state, x0, 0, a_matches_per_bot, a_timeout, a_is_start=True)
            state["start_fitness"] = fitness
            persist_evolution(state)
            print(f"起点(模倣): 適応度 {fitness:.1%}\n")
        while state["generation"] < target:
            #事前登録の30世代に届く前に CMA-ES の停止条件に当たったら、黙って打ち切らずに止めて相談する
            if es.stop():
                raise SystemExit(f"CMA-ES が {state['generation']} 世代で停止条件に当たりました: {es.stop()}")
            generation = state["generation"] + 1
            pending = state["pending"]
            if pending is None or pending["generation"] != generation:
                pending = {"generation": generation, "solutions": [np.asarray(s).tolist() for s in es.ask()],
                           "fitness": []}
                state["pending"] = pending
                persist_evolution(state)
            for vec in pending["solutions"][len(pending["fitness"]):]:
                fitness = evaluate_and_record(state, np.asarray(vec), generation, a_matches_per_bot, a_timeout)
                #履歴への記録と、この世代の進み具合を、1回の保存でまとめて残す(間で落ちても重複しない)
                pending["fitness"].append(fitness)
                persist_evolution(state)
            es.tell([np.asarray(s) for s in pending["solutions"]], [-f for f in pending["fitness"]])  # cmaは最小化
            state["generation"], state["pending"] = generation, None
            state["generations"].append({"generation": generation, "mean": np.asarray(es.mean).tolist(),
                                         "sigma": float(es.sigma), "fitness_max": max(pending["fitness"]),
                                         "fitness_median": float(np.median(pending["fitness"]))})
            persist_evolution(state)
            print(f"世代{generation:2d}: 最高 {max(pending['fitness']):.1%} / 中央 {np.median(pending['fitness']):.1%}"
                  f" / 通算の最高 {state['best_fitness']:.1%}(起点 {state['start_fitness']:.1%}) / sigma {es.sigma:.2f}")
    finally:
        write_policy(x0, meta)
        print(f"bridge の重みを起点(模倣した方策)に戻しました: {POLICY_PATH}")

    print(f"\n{state['generation']} / {V6_GENERATIONS} 世代まで完了。履歴: {HISTORY_PATH} / 再開情報: {CHECKPOINT_PATH}")
    if state["generation"] < V6_GENERATIONS:
        print("続けるには、Unity を再起動してから同じコマンドを実行してください")
    print("探索時の適応度は選抜に使わない。選抜は、事前登録の手順で測り直してから行う")


def evaluate_and_record(
    a_state: dict, a_vec: np.ndarray, a_generation: int, a_matches_per_bot: int, a_timeout: float,
    a_is_start: bool = False,
) -> float:
    """候補を4性格で評価し、履歴(state["records"])に加えて、適応度を返す.

    保存は呼び出し側が、進み具合の更新とまとめて1回で行う。
    試行番号は評価を始めるたびに新しくし、始める前に保存する(やり直しで同じ番号を送ると、止める前から
    Unity で走っていた試行の結果を取り違えうる。C20)。地形は世代ごとの区画で、同じ世代の候補は同じ並びで戦う。
    """
    trial_base = EVOLVE_TRIAL_BASE + a_state["attempts"] * len(EVOLVE_BOTS)
    a_state["attempts"] += 1
    persist_evolution(a_state)
    map_seed = EVOLVE_SEED_BASE + a_generation * len(EVOLVE_BOTS) * a_matches_per_bot
    #battle_data.csv には試行番号の列が無く、同じ世代の候補は同じ地形・同じ相手なので、行と候補を時刻で結びつける
    started_at = datetime.now().isoformat(timespec="seconds")
    result = evaluate_personalities(a_vec, a_state["meta"], trial_base, a_matches_per_bot, map_seed, a_timeout,
                                    SOURCE_OPTIMIZE)
    a_state["records"].append({
        "trial": trial_base, "generation": a_generation, "is_start": a_is_start,
        "fitness": result["fitness"], "by_bot": result["by_bot"], "draws_by_bot": result["draws_by_bot"],
        "map_seed": map_seed, "started_at": started_at, "finished_at": datetime.now().isoformat(timespec="seconds"),
        "weightsFlat": a_vec[:N_WEIGHTS].tolist(), "biases": a_vec[N_WEIGHTS:].tolist(),
    })
    if not a_is_start and result["fitness"] > a_state["best_fitness"]:
        a_state["best_fitness"], a_state["best_vec"] = result["fitness"], a_vec.tolist()
    print(f"  世代{a_generation:2d} 試行#{trial_base}: 適応度 {result['fitness']:.1%} "
          f"({' '.join(f'{w}/{m}' for w, m in result['by_bot'].values())})")
    return result["fitness"]


def persist_evolution(a_state: dict) -> None:
    """チェックポイントを保存し、履歴・世代ごとの記録・探索時のベストを、そこから書き直す(どれもアトミック).

    正本はチェックポイントだけにする。履歴などは毎回そこから作るので、途中で落ちても食い違わない。
    """
    save_checkpoint(a_state)
    write_jsonl(HISTORY_PATH, a_state["records"])
    write_jsonl(GENERATIONS_PATH, a_state["generations"])
    if a_state["best_fitness"] >= 0:
        save_best(np.asarray(a_state["best_vec"]), a_state["meta"], a_state["best_fitness"])


def write_jsonl(a_path: Path, a_rows: list[dict]) -> None:
    tmp = a_path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(row) + "\n" for row in a_rows), encoding="utf-8")
    os.replace(tmp, a_path)


def ensure_bridge_is_from_evolution(a_state: dict) -> None:
    """再開の前に、bridge の重みが起点か、この進化で評価した(する)候補のどれかであることを確かめる.

    違えば、チャンクの合間にほかの作業(模倣の学習のやり直しなど)が bridge を書き換えている。
    そのまま再開すると、終了時に古い起点で上書きしてしまうので止める。
    """
    if not POLICY_PATH.exists():
        return
    current = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    vec = np.array(list(current["weightsFlat"]) + list(current["biases"]))
    known = [a_state["x0"]] + [r["weightsFlat"] + r["biases"] for r in a_state["records"]]
    if a_state["pending"]:
        known += a_state["pending"]["solutions"]
    if not any(np.allclose(vec, k) for k in known):
        raise SystemExit(f"bridge の重みが、この進化の起点とも候補とも違います: {POLICY_PATH}\n"
                         "チャンクの合間に書き換えられた可能性があります。確かめてから再開してください")


def run_selection(a_timeout: float) -> None:
    """v6 の選抜(段階7。EnemyAIPro.md 23章の事前登録どおり).

    候補: 進化の履歴の適応度の上位 SELECT_TOP(境界と同点は全員)+ CMA-ES の最後の分布の中心。起点も参考に測る(選ばない)。
    全候補を、追試の地形区画で4性格×SELECT_MATCHES_PER_BOT試合ずつ、同じ並びで測り直す。
    性格ごとに1周ずつ回し、奇数番目の周は候補を逆順に回す(ABBA。時間とともに変わる要因が、特定の候補にだけ乗らないように)。
    1回測るたびに SELECTION_PATH へ保存し、再実行で続きから再開する。試行番号は測るたびに新しくする(C20)。
    """
    config = {"top": SELECT_TOP, "matches_per_bot": SELECT_MATCHES_PER_BOT, "seed_base": SELECT_SEED_BASE,
              "bots": list(EVOLVE_BOTS)}
    if SELECTION_PATH.exists():
        state = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
        if "result" in state:
            #選抜は1回だけ(測り直しの結果を見てから選び直さない)
            chosen = state["candidates"][state["result"]["chosen"]]
            raise SystemExit(f"選抜は済んでいます: v6 = {chosen['label']}({SELECTION_PATH.name}・{V6_POLICY_PATH.name})")
        if state["config"] != config:
            raise SystemExit(f"{SELECTION_PATH.name} の設定が今回と違います: 記録 {state['config']} / 今回 {config}")
        ensure_bridge_is_known(state["x0"], [c["vec"] for c in state["candidates"]])
        print(f"続きから再開: {len(state['runs'])} / {len(state['candidates']) * len(EVOLVE_BOTS)} 済み")
    else:
        ensure_result_not_in_select_band()
        state = build_selection_state()
        state["config"] = config
        save_selection(state)
    x0, meta = np.array(state["x0"]), state["meta"]
    done = {(r["candidate"], r["bot"]) for r in state["runs"]}
    n_cand = len(state["candidates"])
    try:
        for bot_index, cand_index in selection_schedule(n_cand):
            bot = EVOLVE_BOTS[bot_index]
            if (cand_index, bot) in done:
                continue
            cand = state["candidates"][cand_index]
            trial = SELECT_TRIAL_BASE + state["attempts"]
            state["attempts"] += 1
            save_selection(state)
            map_seed = SELECT_SEED_BASE + bot_index * SELECT_MATCHES_PER_BOT
            #battle_data.csv には試行番号の列が無く、全候補が同じ地形・同じ相手なので、行と候補を時刻で結びつける
            started_at = datetime.now().isoformat(timespec="seconds")
            write_policy(np.asarray(cand["vec"]), meta)
            write_params(trial, {}, SELECT_MATCHES_PER_BOT, LEARNED_AI, source=SOURCE_SELECT,
                         map_seed=map_seed, bot_type=bot)
            result = wait_for_result(trial, a_timeout)
            #試合数が足りないと「全候補で同じ並び」の前提が崩れるので止める
            if int(result["matches"]) != SELECT_MATCHES_PER_BOT:
                raise SystemExit(f"試行#{trial} の試合数が {result['matches']} です({SELECT_MATCHES_PER_BOT} のはず)")
            state["runs"].append({"candidate": cand_index, "bot": bot, "trial": trial, "map_seed": map_seed,
                                  "wins": int(result["enemy_wins"]), "matches": int(result["matches"]),
                                  "draws": int(result.get("draws", 0)), "started_at": started_at,
                                  "finished_at": datetime.now().isoformat(timespec="seconds")})
            save_selection(state)
            print(f"  {bot} {cand['label']}: {result['enemy_wins']}/{result['matches']}")
    finally:
        write_policy(x0, meta)
        print(f"bridge の重みを起点(模倣した方策)に戻しました: {POLICY_PATH}")

    if len(state["runs"]) < n_cand * len(EVOLVE_BOTS):
        print("まだ途中です。同じコマンドで続きを回してください")
        return
    state["result"] = decide_selection(state)
    save_selection(state)


def selection_schedule(a_n_candidates: int) -> list[tuple[int, int]]:
    """(性格の番号, 候補の番号)の順番。偶数番目の周は候補を順に、奇数番目の周は逆順に回す(ABBA).

    4周の平均で、どの候補も周の中のちょうど真ん中の位置で測られる(周ごとに順番をずらすだけでは、候補ごとに偏った)。
    """
    order = []
    for bot_index in range(len(EVOLVE_BOTS)):
        cands = range(a_n_candidates) if bot_index % 2 == 0 else reversed(range(a_n_candidates))
        order += [(bot_index, cand) for cand in cands]
    return order


def ensure_result_not_in_select_band() -> None:
    """新しく選抜を始めるとき、result.json の試行番号が選抜の帯の中なら止める.

    選抜の記録を消して始め直すと試行番号が帯の先頭からになり、残っている result.json と同じ番号だと、
    Unity は試行を始めず、Python は古い結果をそのまま読んでしまう。
    """
    if not RESULT_PATH.exists():
        return
    trial = json.loads(RESULT_PATH.read_text(encoding="utf-8")).get("trial", -1)
    if SELECT_TRIAL_BASE <= trial < NOISE_TRIAL_BASE:
        raise SystemExit(f"result.json の試行番号 {trial} が、選抜の帯の中です。前の選抜の記録がないか確かめてください")


def ensure_bridge_is_known(a_x0: list, a_vecs: list) -> None:
    """再開の前に、bridge の重みが起点か候補のどれかであることを確かめる(違えば、合間に書き換えられている)."""
    if not POLICY_PATH.exists():
        return
    current = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    vec = np.array(list(current["weightsFlat"]) + list(current["biases"]))
    if not any(np.allclose(vec, known) for known in [a_x0, *a_vecs]):
        raise SystemExit(f"bridge の重みが、起点とも候補とも違います: {POLICY_PATH}\n確かめてから再開してください")


def build_selection_state() -> dict:
    """選抜の候補を、進化の履歴とチェックポイントから決める(一度決めたら記録から読み、選び直さない)."""
    if not CHECKPOINT_PATH.exists():
        raise SystemExit(f"進化のチェックポイント({CHECKPOINT_PATH.name})がありません。先に進化を回してください")
    ckpt = pickle.loads(CHECKPOINT_PATH.read_bytes())
    if ckpt["generation"] < V6_GENERATIONS or ckpt["pending"] is not None:
        raise SystemExit(f"進化が終わっていません({ckpt['generation']} / {V6_GENERATIONS} 世代)")
    evolved = sorted((r for r in ckpt["records"] if not r["is_start"]), key=lambda r: -r["fitness"])
    threshold = round(evolved[SELECT_TOP - 1]["fitness"], FITNESS_DECIMALS)
    top = [r for r in evolved if round(r["fitness"], FITNESS_DECIMALS) >= threshold]
    final_mean = ckpt["generations"][-1]
    if final_mean["generation"] != V6_GENERATIONS:
        raise SystemExit("世代ごとの記録の最後が、最後の世代ではありません")
    candidates = [{"label": f"試行#{r['trial']}(世代{r['generation']}・探索時 {r['fitness']:.1%})", "kind": "top",
                   "trial": r["trial"], "screen_fitness": r["fitness"], "vec": r["weightsFlat"] + r["biases"]}
                  for r in top]
    candidates.append({"label": f"分布の中心(世代{V6_GENERATIONS})", "kind": "mean", "vec": final_mean["mean"]})
    #起点は参考(選ばない)。測り直しで起点を下回る候補ばかりなら、それも結果として記録する
    candidates.append({"label": "起点(模倣)", "kind": "start", "vec": ckpt["x0"]})
    print(f"候補: 上位{SELECT_TOP}(同点を含めて {len(top)})+ 分布の中心 + 起点(参考)")
    return {"x0": ckpt["x0"], "meta": ckpt["meta"], "candidates": candidates, "runs": [], "attempts": 0}


def decide_selection(a_state: dict) -> dict:
    """測り直した均等平均が最も高い候補を v6 にする(同点なら4性格の最低値が高い方。起点は選ばない)."""
    rows = []
    for index, cand in enumerate(a_state["candidates"]):
        rates = {r["bot"]: r["wins"] / r["matches"] for r in a_state["runs"] if r["candidate"] == index}
        rows.append({"candidate": index, "label": cand["label"], "kind": cand["kind"],
                     "mean": float(np.mean([rates[b] for b in EVOLVE_BOTS])),
                     "min": float(min(rates[b] for b in EVOLVE_BOTS)), "by_bot": rates})
    selectable = [r for r in rows if r["kind"] != "start"]
    rank_key = lambda r: (round(r["mean"], FITNESS_DECIMALS), round(r["min"], FITNESS_DECIMALS))  # noqa: E731
    chosen = max(selectable, key=rank_key)
    #均等平均も最低値も同じ候補が残ったときは、候補の並び(探索時の適応度の高い順)の先を選ぶ。事前登録に無い決め方なので記録する
    tied_on_both = [r["candidate"] for r in selectable if rank_key(r) == rank_key(chosen)]
    start = next(r for r in rows if r["kind"] == "start")
    all_below_start = all(r["mean"] < start["mean"] for r in selectable)
    print(f"\n=== 選抜(4性格×{SELECT_MATCHES_PER_BOT}試合で測り直し。均等平均の高い順) ===")
    for r in sorted(rows, key=lambda r: (-r["mean"], -r["min"])):
        mark = " ← v6" if r is chosen else (" (参考)" if r["kind"] == "start" else "")
        rates = " ".join(f"{r['by_bot'][b]:.0%}" for b in EVOLVE_BOTS)
        print(f"  {r['mean']:.1%}(最低 {r['min']:.0%}| {rates}) {r['label']}{mark}")
    if all_below_start:
        print("どの候補も、測り直しで起点を下回りました(事前登録の手順4: 記録したうえで、手順どおり v6 を選ぶ)")
    if len(tied_on_both) > 1:
        print(f"均等平均も最低値も同じ候補が {len(tied_on_both)} つあり、候補の並びの先を選びました: {tied_on_both}")
    vec = np.asarray(a_state["candidates"][chosen["candidate"]]["vec"])
    V6_POLICY_PATH.write_text(json.dumps({**a_state["meta"], "weightsFlat": vec[:N_WEIGHTS].tolist(),
                                          "biases": vec[N_WEIGHTS:].tolist(), "selection": chosen}, ensure_ascii=False),
                              encoding="utf-8")
    print(f"v6 の重みを書き出し: {V6_POLICY_PATH}")
    return {"rows": rows, "chosen": chosen["candidate"], "all_below_start": all_below_start,
            "tied_on_both": tied_on_both}


def export_policies(a_trials: list[int]) -> None:
    """選抜の候補のうち指定した試行の重みを、Learned AI が名前で読む場所(ml/bridge/policies/<試行番号>.json)へ書き出す.

    v6 の決戦(ab_ai_test.py の腕 learned#<試行番号>)と、対人で戦うとき(OptionSetting の learnedPolicyName)に使う。
    重みは選抜の記録(selection_v6.json)の候補から取る。同じ名前で中身の違うファイルがあれば上書きせずに止める。
    """
    state = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
    by_trial = {c["trial"]: c for c in state["candidates"] if c["kind"] == "top"}
    missing = [t for t in a_trials if t not in by_trial]
    if missing:
        raise SystemExit(f"選抜の候補にない試行です: {missing}(候補: {sorted(by_trial)})")
    POLICIES_DIR.mkdir(parents=True, exist_ok=True)
    for trial in a_trials:
        vec = np.asarray(by_trial[trial]["vec"])
        payload = {**state["meta"], "weightsFlat": vec[:N_WEIGHTS].tolist(), "biases": vec[N_WEIGHTS:].tolist(),
                   "candidate": by_trial[trial]["label"]}
        path = POLICIES_DIR / f"{trial}.json"
        if path.exists():
            current = json.loads(path.read_text(encoding="utf-8"))
            if current["weightsFlat"] + current["biases"] != payload["weightsFlat"] + payload["biases"]:
                raise SystemExit(f"{path} に別の重みがあります。上書きしないで止めました")
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        print(f"書き出し: {path}({by_trial[trial]['label']})")


def save_selection(a_state: dict) -> None:
    tmp = SELECTION_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(a_state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, SELECTION_PATH)


def ensure_start_matches_noise_tests(a_x0: np.ndarray) -> None:
    """起点(bridge の重み)が、評価のぶれの試験で使った起点と同じか確かめる.

    違えば、bridge に試験の候補などが残っているか、模倣を学習し直している。事前登録の起点と違うので止める。
    試験の記録が1つも無いときも止める(事前登録の起点を確かめられないため)。
    """
    paths = sorted(NOISE_TEST_DIR.glob(NOISE_TEST_PATTERN))
    if not paths:
        raise SystemExit(f"評価のぶれの試験の記録({NOISE_TEST_PATTERN})が見つからず、起点を確かめられません")
    for path in paths:
        recorded = np.array(json.loads(path.read_text(encoding="utf-8"))["x0"])
        if not np.allclose(recorded, a_x0):
            raise SystemExit(f"bridge の重みが、{path.name} の起点と違います。事前登録の起点(段階4の模倣方策)を確かめてください")


if __name__ == "__main__":
    main()
