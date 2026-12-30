using System.Collections;
using UnityEngine;
using UnityEngine.SceneManagement;

/// <summary>
/// 画面を雲で包んで隠してから、次のシーンへ移る。各シーンに1つ置く。
/// </summary>
[RequireComponent(typeof(CanvasGroup))]
public class SceneChanger : MonoBehaviour
{
    public const string TITLE = "TitleScene";
    public const string CUSTOM = "CustomScene";
    public const string MAIN = "MainScene";
    public const string RESULT = "ResultScene";

    // シーンを読み込んだ直後は1フレームがとても長く、そのまま進めると一瞬で晴れてしまう(秒)
    private const float MAX_STEP = 1f / 30f;
    // 晴れていく途中で、ボタンを押せるようにする所
    private const float OPERABLE_PROGRESS = 0.5f;

    [Tooltip("画面を包む雲")]
    [SerializeField] private CloudCover _clouds;

    [Header("時間")]
    [Tooltip("雲がわき上がって、画面を包むまでの時間(秒)")]
    [SerializeField, Min(0.01f)] private float CLOSE_TIME = 0.75f;
    [Tooltip("雲が左右に割れて、晴れるまでの時間(秒)")]
    [SerializeField, Min(0.01f)] private float OPEN_TIME = 1f;

    [Header("音")]
    [Tooltip("雲がわき上がる音")]
    [SerializeField] private SoundData CLOSE_SOUND;
    [Tooltip("雲が晴れる音")]
    [SerializeField] private SoundData OPEN_SOUND;

    private CanvasGroup _blocker;
    // 覆う・晴れるの進み具合。1 で全部覆っている
    private float _progress = 1f;
    private bool _isSplit = true;
    private bool _isChanging;

    void Awake()
    {
        _blocker = GetComponent<CanvasGroup>();
    }

    IEnumerator Start()
    {
        _clouds.Show(1f, _isSplit);
        SoundPlayer.Play(OPEN_SOUND, transform.position);
        // 晴れきるまで待たせると、見えているのに押せない時間ができる。割れてきたら、下にあるボタンを押せるようにする
        yield return Move(OPERABLE_PROGRESS, OPEN_TIME);
        _blocker.blocksRaycasts = false;
        yield return Move(0f, OPEN_TIME);
    }

    public void ChangeTo(string a_scene)
    {
        // ボタンの連打で、同じシーンを何度も読み込まないようにする
        if (_isChanging)
        {
            return;
        }
        _isChanging = true;
        StopAllCoroutines();
        StartCoroutine(Change(a_scene));
    }

    private IEnumerator Change(string a_scene)
    {
        _blocker.blocksRaycasts = true;
        // まだ晴れきっていなければ、割れた雲をそのまま閉じる。わき上がる形に変えると、雲が一瞬で飛び移って見える
        if (_progress <= 0f)
        {
            _isSplit = false;
        }
        SoundPlayer.Play(CLOSE_SOUND, transform.position);
        yield return Move(1f, CLOSE_TIME);
        SceneManager.LoadScene(a_scene);
    }

    private IEnumerator Move(float a_goal, float a_time)
    {
        while (_progress != a_goal)
        {
            float step = Mathf.Min(Time.unscaledDeltaTime, MAX_STEP);
            _progress = Mathf.MoveTowards(_progress, a_goal, step / a_time);
            _clouds.Show(Mathf.SmoothStep(0f, 1f, _progress), _isSplit);
            yield return null;
        }
    }
}
