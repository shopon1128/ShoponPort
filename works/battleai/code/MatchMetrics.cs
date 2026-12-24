using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;

/// <summary>試合の結末。時間切れの引き分けも1試合として記録するため、勝敗の2値ではなく3値で持つ</summary>
public enum MatchOutcome
{
    PlayerWin,
    EnemyWin,
    Draw,
}

/// <summary>
/// 1試合分の対戦メトリクス(命中率・戦術滞在時間・残HPなど)を集計し、決着時にConsoleへ出力する。
/// 同時にCSVへ1試合1行で追記し、試合をまたいだ分析・学習用データとして蓄積する
/// </summary>
public class MatchMetrics : MonoBehaviour
{
    //v6準備形式(winner列で引き分けも記録、source/shuffle/match_id/map_seed列を追加)。
    //旧形式はbattle_data_before_v6prep.csvとしてアーカイブした(違いはDocs/v6PrepChanges.md)
    private const string CSV_FILE_NAME = "battle_data.csv";
    private const string CSV_TIMESTAMP_FORMAT = "yyyy-MM-dd HH:mm:ss";
    private const string HUMAN_OPPONENT_LABEL = "player";//対戦相手が人間のときのopponent列の値
    //winner列の値。列名をplayer_winから変えたのは、引き分けを0(=敵の勝ち)と読む古い分析コードをエラーで止めるため
    private const string WINNER_PLAYER_LABEL = "player";
    private const string WINNER_ENEMY_LABEL = "enemy";
    private const string WINNER_DRAW_LABEL = "draw";
    //source列(収集経路)の値。試行中はPython側が書いた値(OptimizationRunner.TrialSource)を使う
    private const string SOURCE_PLAYER_LABEL = "player";//人間が遊んだ
    private const string SOURCE_AUTO_LABEL = "auto";//OptionSettingの自動対戦(Python連携なし)
    private const string SOURCE_BOT_LABEL = "bot";//ボットの1試合を手動で観戦した

    public static MatchMetrics Instance { get; private set; }

    [SerializeField] private OptionSetting _optionSetting;//CSV保存のON/OFF設定

    private int _playerShots;
    private int _playerHits;
    private int _enemyShots;
    private int _enemyHits;
    private readonly Dictionary<string, float> _tacticTimes = new();
    private int _feintAttempts;
    private int _feintHiddenCount;//フェイントを使った見失いエピソードの数
    private float _feintHiddenTotal;//同・合計隠密時間
    private int _plainHiddenCount;//フェイント無しの見失いエピソードの数
    private float _plainHiddenTotal;//同・合計隠密時間
    private CharaData _enemyData;
    private bool _isLogged;

    //リザルト画面に表示する集計結果(決着するまではnull)
    public MatchResultSummary ResultSummary { get; private set; }

    void Awake()
    {
        Instance = this;
    }

    //敵の残HP表示用に、敵の実データを登録してもらう
    public void RegisterEnemy(CharaData a_enemyData)
    {
        _enemyData = a_enemyData;
    }

    public void CountShot(bool a_isEnemyBullet)
    {
        if (a_isEnemyBullet)
        {
            _enemyShots++;
        }
        else
        {
            _playerShots++;
        }
    }

    public void CountHit(bool a_isEnemyBullet)
    {
        if (a_isEnemyBullet)
        {
            _enemyHits++;
        }
        else
        {
            _playerHits++;
        }
    }

    public void ReportTacticTime(string a_tacticLabel, float a_deltaTime)
    {
        _tacticTimes.TryGetValue(a_tacticLabel, out float total);
        _tacticTimes[a_tacticLabel] = total + a_deltaTime;
    }

    public void CountFeintAttempt()
    {
        _feintAttempts++;
    }

    /// <summary>
    /// 見失いエピソード(視界を切ってから再発見されるまで)の記録。
    /// フェイントの効果は「あり/なしの平均隠密時間の差」として測る(単発の成否は因果を観測できないため判定しない)
    /// </summary>
    public void ReportHiddenEpisode(float a_duration, bool a_usedFeint)
    {
        if (a_usedFeint)
        {
            _feintHiddenCount++;
            _feintHiddenTotal += a_duration;
        }
        else
        {
            _plainHiddenCount++;
            _plainHiddenTotal += a_duration;
        }
    }

    /// <summary>試合の結末を記録する。決着時はResultManager、時間切れの引き分けはAutoBattleRunnerが呼ぶ</summary>
    public void LogMatchResult(MatchOutcome a_outcome)
    {
        if (_isLogged)
        {
            return;
        }
        _isLogged = true;

        //開いたままの見失いエピソードを、サマリ構築より先に打ち切り記録してもらう
        if (EnemyAIPro.Instance != null)
        {
            EnemyAIPro.Instance.FlushHiddenEpisode();
        }

        float playerHp = Player.Instance != null ? Player.Instance.Data.nowHp : 0f;
        float enemyHp = _enemyData != null ? _enemyData.nowHp : 0f;

        //戦術は滞在時間の長い順に並べて出す
        List<KeyValuePair<string, float>> sortedTactics = new(_tacticTimes);
        sortedTactics.Sort((a_lhs, a_rhs) => a_rhs.Value.CompareTo(a_lhs.Value));

        Debug.Log(BuildConsoleSummary(a_outcome, playerHp, enemyHp, sortedTactics));
        ResultSummary = BuildResultSummary(playerHp, enemyHp);
        AppendCsvRow(a_outcome, playerHp, enemyHp);
    }

    //Console用のサマリ(日本語。戦術は英字キーのままにしてCSVの列名と対応を取りやすくする)
    private string BuildConsoleSummary(MatchOutcome a_outcome, float a_playerHp, float a_enemyHp, List<KeyValuePair<string, float>> a_sortedTactics)
    {
        string outcomeText = a_outcome switch
        {
            MatchOutcome.PlayerWin => "プレイヤーの勝ち",
            MatchOutcome.EnemyWin => "敵の勝ち",
            _ => "引き分け(時間切れ)",
        };
        StringBuilder builder = new();
        builder.AppendLine($"[MatchMetrics] 決着: {outcomeText} | 試合時間 {Time.timeSinceLevelLoad:F1}秒 | 残HP: プレイヤー {a_playerHp:F0} / 敵 {a_enemyHp:F0}");
        builder.AppendLine($"  命中率: プレイヤー {_playerHits}/{_playerShots} ({ToRateText(_playerHits, _playerShots)}) | 敵 {_enemyHits}/{_enemyShots} ({ToRateText(_enemyHits, _enemyShots)})");
        if (a_sortedTactics.Count > 0)
        {
            builder.Append("  戦術滞在: ");
            AppendTacticTimes(builder, a_sortedTactics);
            builder.AppendLine();
        }
        if (_feintHiddenCount > 0 || _plainHiddenCount > 0)
        {
            builder.Append($"  見失い平均: フェイントあり {ToAverage(_feintHiddenTotal, _feintHiddenCount):F1}秒×{_feintHiddenCount}回 / なし {ToAverage(_plainHiddenTotal, _plainHiddenCount):F1}秒×{_plainHiddenCount}回 (フェイント試行 {_feintAttempts}回)");
        }
        return builder.ToString();
    }

    //リザルト画面用の集計結果。表示の仕方(グラフ・文言)は表示側に任せ、ここでは数値だけを渡す
    private MatchResultSummary BuildResultSummary(float a_playerHp, float a_enemyHp)
    {
        float playerMaxHp = Player.Instance != null ? Player.Instance.Data.MaxHp : 0f;
        float enemyMaxHp = _enemyData != null ? _enemyData.MaxHp : 0f;

        float[] tacticSeconds = new float[TacticCatalog.Count];
        for (int i = 0; i < TacticCatalog.Count; i++)
        {
            _tacticTimes.TryGetValue(TacticCatalog.Label(TacticCatalog.ALL[i]), out tacticSeconds[i]);
        }

        return new MatchResultSummary(
            Time.timeSinceLevelLoad,
            new CombatantStats(a_playerHp, playerMaxHp, _playerShots, _playerHits),
            new CombatantStats(a_enemyHp, enemyMaxHp, _enemyShots, _enemyHits),
            tacticSeconds,
            _feintHiddenCount, ToAverage(_feintHiddenTotal, _feintHiddenCount),
            _plainHiddenCount, ToAverage(_plainHiddenTotal, _plainHiddenCount));
    }

    //敵AIの種類をCSV用の文字列にする
    private string GetAiTypeText()
    {
        //試行パラメータ適用中はメニュー選択ではなく試行番号を記録する(最適化・A/Bのアームを区別するため)。
        //実際に出撃したAIを記録する(Shuffleの抽選結果やA/Bの上書きを反映済み)。
        //メニューの選択(OptionSetting)を見ると、Shuffle時に全試合が"shuffle"になり分析できなくなる
        //出撃したAIが分からないときは推測せずunknownと書く(以前はPro有無から"pro_optimized_v1"/"base"と推測しており、
        //別のAIでもその名前で記録されうるため)
        //名前で選んだ候補の重みなら「learned#52008」のように残す(EnemySpawner.SpawnedAiLabel)
        return OptimizationRunner.AppliedTrialLabel ?? EnemySpawner.SpawnedAiLabel;
    }

    //対戦相手をCSV用の文字列にする。人間なら"player"、ボットならその性格名(例: "bot_standard")。
    //旧形式のis_bot列(1/0)を置き換えたもので、1→bot_standard / 0→player に対応する
    private string GetOpponentText()
    {
        return PlayerBot.Instance != null ? PlayerBot.Instance.CsvLabel : HUMAN_OPPONENT_LABEL;
    }

    //収集経路をCSV用の文字列にする。Shuffleでの収集とA/B対戦などを分析時に分けられるようにする
    private string GetSourceText()
    {
        string trialSource = OptimizationRunner.TrialSource;
        if (trialSource != null)
        {
            return trialSource;
        }
        if (PlayerBot.Instance == null)
        {
            return SOURCE_PLAYER_LABEL;
        }
        return AutoBattleRunner.IsRunning ? SOURCE_AUTO_LABEL : SOURCE_BOT_LABEL;
    }

    private static string ToWinnerText(MatchOutcome a_outcome) => a_outcome switch
    {
        MatchOutcome.PlayerWin => WINNER_PLAYER_LABEL,
        MatchOutcome.EnemyWin => WINNER_ENEMY_LABEL,
        _ => WINNER_DRAW_LABEL,
    };

    private static string BuildCsvHeader()
    {
        StringBuilder header = new();
        header.Append("timestamp,winner,duration_sec,player_hp,enemy_hp,");
        header.Append("player_shots,player_hits,enemy_shots,enemy_hits,");
        header.Append("feint_attempts,feint_hidden_count,feint_hidden_avg,plain_hidden_count,plain_hidden_avg");
        foreach (Tactic tactic in TacticCatalog.ALL)
        {
            header.Append($",tactic_{TacticCatalog.Label(tactic).ToLowerInvariant()}");
        }
        header.Append(",ai_type,opponent,source,shuffle,match_id,map_seed");
        return header.ToString();
    }

    //1試合1行でCSVに追記する(試合をまたいだ分析・学習用データ)
    private void AppendCsvRow(MatchOutcome a_outcome, float a_playerHp, float a_enemyHp)
    {
        //タイトルの設定でCSV保存がOFFなら書かない
        if (!_optionSetting.saveCsv)
        {
            return;
        }

        try
        {
            string directory = ProjectPaths.MetricsDirectory;
            Directory.CreateDirectory(directory);
            string path = Path.Combine(directory, CSV_FILE_NAME);

            //小数点の書式が実行環境の言語設定に依存しないよう、必ずInvariantCultureで書く
            CultureInfo culture = CultureInfo.InvariantCulture;
            StringBuilder row = new();
            row.Append(System.DateTime.Now.ToString(CSV_TIMESTAMP_FORMAT, culture));
            row.Append($",{ToWinnerText(a_outcome)}");
            row.Append($",{Time.timeSinceLevelLoad.ToString("F1", culture)}");
            row.Append($",{a_playerHp.ToString("F0", culture)},{a_enemyHp.ToString("F0", culture)}");
            row.Append($",{_playerShots},{_playerHits},{_enemyShots},{_enemyHits}");
            row.Append($",{_feintAttempts},{_feintHiddenCount},{ToAverage(_feintHiddenTotal, _feintHiddenCount).ToString("F2", culture)}");
            row.Append($",{_plainHiddenCount},{ToAverage(_plainHiddenTotal, _plainHiddenCount).ToString("F2", culture)}");
            foreach (Tactic tactic in TacticCatalog.ALL)
            {
                _tacticTimes.TryGetValue(TacticCatalog.Label(tactic), out float time);
                row.Append($",{time.ToString("F1", culture)}");
            }
            row.Append($",{GetAiTypeText()},{GetOpponentText()}");
            row.Append($",{GetSourceText()},{(EnemySpawner.SpawnedByShuffle ? 1 : 0)}");
            row.Append($",{MatchSession.MatchId},{MapGenerator.Instance.MapSeed}");
            CsvAppender.TryAppend(path, BuildCsvHeader(), new[] { row.ToString() });
            AppendRandomBotRow(directory);
        }
        catch (System.Exception exception)
        {
            //WebGLなどファイル書き込みできない環境では諦める(ゲーム進行は止めない)
            Debug.LogWarning($"[MatchMetrics] CSV保存に失敗: {exception.Message}");
        }
    }

    //相手がランダム性格ボットなら、引いた設定値を match_id と一緒に別ファイルへ残す
    //(battle_data.csv の形式を変えずに、あとで「どんな性格に弱いか」を分析できるように。v6Plan 8.4)
    private void AppendRandomBotRow(string a_directory)
    {
        if (PlayerBot.Instance == null || PlayerBot.Instance.CsvLabel != BotRandomizer.CSV_LABEL)
        {
            return;
        }
        string path = Path.Combine(a_directory, BotRandomizer.LOG_FILE_NAME);
        string row = BotRandomizer.BuildLogRow(MatchSession.MatchId, PlayerBot.Instance.Personality);
        CsvAppender.TryAppend(path, BotRandomizer.BuildLogHeader(), new[] { row });
    }

    private float ToAverage(float a_total, int a_count)
    {
        return a_count > 0 ? a_total / a_count : 0f;
    }

    //戦術ごとの滞在時間を並べる(CSVの列名と対応を取りやすいよう、英字キーのまま出す)
    private void AppendTacticTimes(StringBuilder a_builder, List<KeyValuePair<string, float>> a_sortedTactics)
    {
        for (int i = 0; i < a_sortedTactics.Count; i++)
        {
            a_builder.Append($"{a_sortedTactics[i].Key} {a_sortedTactics[i].Value:F1}s");
            if (i < a_sortedTactics.Count - 1)
            {
                a_builder.Append(" / ");
            }
        }
    }

    private string ToRateText(int a_hits, int a_shots)
    {
        return a_shots > 0 ? $"{(float)a_hits / a_shots:P1}" : "-";
    }
}
