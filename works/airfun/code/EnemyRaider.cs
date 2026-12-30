using UnityEngine;

/// <summary>
/// 敵の高速機の動き。プレイヤーへまっすぐ突っ込み、すれ違ったら遠くまで抜けてから戻ってくる。
/// </summary>
public class EnemyRaider : EnemyPilot
{
    [Header("突っ込む")]
    [Tooltip("プレイヤーにこの距離まで近づいたら、狙うのをやめて横を抜ける(m)")]
    [SerializeField, Min(0f)] private float PASS_DISTANCE = 100f;
    [Tooltip("横を抜けるとき、プレイヤーからどれだけ外すか(m)。小さいとぶつかる")]
    [SerializeField, Min(0f)] private float PASS_GAP = 25f;

    [Header("抜ける")]
    [Tooltip("プレイヤーからこの距離まで離れたら、引き返す(m)")]
    [SerializeField, Min(0f)] private float RETURN_DISTANCE = 220f;
    [Tooltip("離れきれなくても、この時間がたったら引き返す(秒)。並んで飛ばれると、いつまでも離れないため")]
    [SerializeField, Min(0f)] private float MAX_PASS_TIME = 5f;

    [Header("引き返す")]
    [Tooltip("行きたい向きがこれより外れていると、小さく回るために減速する(度)")]
    [SerializeField, Range(0f, 180f)] private float SLOW_TURN_ANGLE = 40f;

    private Vector3 _direction;
    private Vector3 _passDir;
    private float _passEndTime;
    private bool _isPassing;

    protected override Vector3 DecideDirection()
    {
        if (_isPassing && (PlayerDistance > RETURN_DISTANCE || Time.time >= _passEndTime))
        {
            _isPassing = false;
        }
        else if (!_isPassing && PlayerDistance < PASS_DISTANCE)
        {
            _isPassing = true;
            _passEndTime = Time.time + MAX_PASS_TIME;
            _passDir = ChoosePassDirection();
        }

        // 今いる場所へ向かうと後ろに付くだけになるので、進む先へ向かい、すれ違うようにする
        _direction = _isPassing ? _passDir : ToMeetingPoint().normalized;
        return _direction;
    }

    protected override float DecideThrottle()
    {
        return Vector3.Angle(Flight.Heading, _direction) > SLOW_TURN_ANGLE ? -1f : 1f;
    }

    private Vector3 ToMeetingPoint()
    {
        return LeadAim.Predict(transform.position, PlayerBody, Flight.Speed) - transform.position;
    }

    private Vector3 ChoosePassDirection()
    {
        // 上下に傾いたまま抜けると、上下の端まで飛んでいってしまうので、水平に抜ける
        Vector3 ahead = Vector3.ProjectOnPlane(ToMeetingPoint(), Vector3.up);
        Vector3 side = Vector3.Cross(Vector3.up, ahead).normalized;
        // プレイヤーが進む側へ外すと、進路をふさいでぶつかる。後ろ側へ外す
        float awaySign = Vector3.Dot(PlayerBody.linearVelocity, side) > 0f ? -1f : 1f;
        return (ahead + side * (awaySign * PASS_GAP)).normalized;
    }
}
