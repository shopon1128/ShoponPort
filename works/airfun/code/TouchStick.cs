using UnityEngine;
using UnityEngine.EventSystems;

/// <summary>
/// 前後で加速と減速、左右で曲がるスティック。この範囲のどこを触っても、触った所に出る。
/// 決まった場所だけだと、画面を見ずに指を置き直したときに外してしまう。
/// </summary>
public class TouchStick : MonoBehaviour, IPointerDownHandler, IDragHandler, IPointerUpHandler, IInitializePotentialDragHandler
{
    [Header("参照")]
    [Tooltip("台。この範囲の左下を基準に置く")]
    [SerializeField] private RectTransform _base;
    [Tooltip("指についてくる球。台の子")]
    [SerializeField] private RectTransform _ball;
    [SerializeField] private CanvasGroup _look;

    [Header("操作の感じ")]
    [Tooltip("いっぱいに倒したときの、球の動く幅(画面の高さを 1080 としたときの長さ)")]
    [SerializeField, Min(1f)] private float RADIUS = 120f;
    [Tooltip("倒してもまだ効かない範囲(動く幅に対する割合)。前後と左右で別々に見るので、前へ倒すつもりが少し横へずれても、曲がらない")]
    [SerializeField, Range(0f, 0.5f)] private float SLACK = 0.25f;

    [Header("見た目")]
    [Tooltip("触っていないときの濃さ")]
    [SerializeField, Range(0f, 1f)] private float REST_ALPHA = 0.6f;

    private RectTransform _area;
    private Vector2 _homePos;
    private int? _pointerId;

    /// <summary>倒し具合。x が右、y が前で、それぞれ -1〜1。</summary>
    public Vector2 Value { get; private set; }

    void Awake()
    {
        _area = (RectTransform)transform;
        _homePos = _base.anchoredPosition;
        _look.alpha = REST_ALPHA;
    }

    // 触ったまま一時停止すると、指を離したことが届かない
    void OnDisable()
    {
        Release();
    }

    public void OnInitializePotentialDrag(PointerEventData a_data)
    {
        // 少し動かしただけでは始まらない決まりを切る。残すと、細かい狙いが効かない
        a_data.useDragThreshold = false;
    }

    public void OnPointerDown(PointerEventData a_data)
    {
        if (_pointerId.HasValue)
        {
            return;
        }
        _pointerId = a_data.pointerId;
        _look.alpha = 1f;
        Vector2 touchPos = ToAreaPos(a_data);
        _base.anchoredPosition = KeepInside(touchPos);
        Tilt(touchPos);
    }

    public void OnDrag(PointerEventData a_data)
    {
        if (a_data.pointerId == _pointerId)
        {
            Tilt(ToAreaPos(a_data));
        }
    }

    public void OnPointerUp(PointerEventData a_data)
    {
        if (a_data.pointerId == _pointerId)
        {
            Release();
        }
    }

    private void Tilt(Vector2 a_touchPos)
    {
        Vector2 offset = a_touchPos - _base.anchoredPosition;
        Vector2 excess = offset - Vector2.ClampMagnitude(offset, RADIUS);
        // 台を指について来させる。置いていくと、逆へ倒すときに、行きすぎたぶんを戻るまで曲がらない
        _base.anchoredPosition = KeepInside(_base.anchoredPosition + excess);

        Vector2 tilt = Vector2.ClampMagnitude(a_touchPos - _base.anchoredPosition, RADIUS);
        _ball.anchoredPosition = tilt;
        Vector2 push = ToSquare(tilt / RADIUS);
        Value = new Vector2(CutSlack(push.x), CutSlack(push.y));
    }

    // 斜めに倒しきると、前後と左右はそれぞれ 0.7 にしかならない。加速しながら曲がっても、どちらも弱まらないようにする
    private static Vector2 ToSquare(Vector2 a_push)
    {
        float longer = Mathf.Max(Mathf.Abs(a_push.x), Mathf.Abs(a_push.y));
        return longer > 0f ? a_push * (a_push.magnitude / longer) : Vector2.zero;
    }

    private float CutSlack(float a_push)
    {
        return Mathf.Sign(a_push) * Mathf.InverseLerp(SLACK, 1f, Mathf.Abs(a_push));
    }

    private void Release()
    {
        _pointerId = null;
        Value = Vector2.zero;
        _ball.anchoredPosition = Vector2.zero;
        _base.anchoredPosition = _homePos;
        _look.alpha = REST_ALPHA;
    }

    // 画面の端に出すと、端のほうへ倒しきれない
    private Vector2 KeepInside(Vector2 a_pos)
    {
        Vector2 max = _area.rect.size - Vector2.one * RADIUS;
        return new Vector2(Mathf.Clamp(a_pos.x, RADIUS, max.x), Mathf.Clamp(a_pos.y, RADIUS, max.y));
    }

    private Vector2 ToAreaPos(PointerEventData a_data)
    {
        RectTransformUtility.ScreenPointToLocalPointInRectangle(_area, a_data.position, a_data.pressEventCamera, out Vector2 pos);
        return pos - _area.rect.min;
    }
}
