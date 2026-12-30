using UnityEngine;

/// <summary>
/// どの種類の敵にも共通する飛び方。行きたい向きへ、他の機体と間を空け、地形を避けながら飛ぶ。
/// どこへ向かい、どれだけ急ぐかは種類ごとに違うので、派生クラスが決める。
/// </summary>
[RequireComponent(typeof(Enemy))]
public abstract class EnemyPilot : MonoBehaviour
{
    // 障害物を避けるときに試す向き。元の向きから少しずつ大きく外し、空いている向きを探す
    private static readonly float[] AVOID_ANGLES = { 25f, 50f, 80f, 110f };
    private const int AVOID_DIRECTIONS = 8;
    // 1つの向きを調べるときに受け取る、道筋にある物の数の上限。島1つの当たり判定が 20 個ほどあるので、余裕を持たせる
    private const int MAX_HITS = 48;
    // すぐ近くの地形から「遠ざかっている」とみなす向き。表面の真上を 1、面と平行を 0 とする割合
    private const float MIN_AWAY = 0.2f;
    // 避ける向きを乗り換えるのに、今の向きよりどれだけ先まで空いている必要があるか(m)
    private const float MIN_GAIN = 10f;
    // 他の機体から離れる強さ(追いかける強さを 1 とする)。1 より大きくし、すぐそばでは離れるほうを優先させる
    private const float PLANE_AVOID_STRENGTH = 2f;
    // 去るとき、プレイヤーからこれだけ離れたら消える(m)。小さくしか見えない距離にする
    private const float LEAVE_DISTANCE = 260f;
    // 島に囲まれるなどして離れきれなくても、この時間がたてば消える(秒)
    private const float MAX_LEAVE_TIME = 10f;
    // 去るときに上へ向く強さ(離れる向きを 1 とする)
    private const float LEAVE_CLIMB = 0.35f;

    [Header("参照")]
    [Tooltip("機体の飛び方の数値")]
    [SerializeField] private FlightStats FLIGHT_STATS;

    [Header("他の機体と間を空ける")]
    [Tooltip("味方やプレイヤーがこれより近いと、離れる向きへ曲がる(m)")]
    [SerializeField, Min(0.1f)] private float PLANE_DISTANCE = 35f;

    [Header("障害物を避ける")]
    [Tooltip("どれだけ先まで調べるか(m)。最高速度で曲がりきるのに必要な距離より長くする")]
    [SerializeField, Min(0f)] private float LOOK_AHEAD = 100f;
    [Tooltip("通り抜けるのに必要な半径(m)。機体の幅の半分より大きくする")]
    [SerializeField, Min(0f)] private float CLEARANCE = 4f;

    private readonly RaycastHit[] _hits = new RaycastHit[MAX_HITS];
    private Enemy _enemy;
    // 地形を避けている間に向かう向き。空いている間は変えない
    private Vector3 _avoidDir;
    private bool _isAvoiding;
    private float _leaveTime;

    protected Transform Player { get; private set; }
    protected Rigidbody PlayerBody { get; private set; }
    protected FlightArea Area { get; private set; }
    protected FlightBody Flight { get; private set; }
    protected float PlayerDistance => Vector3.Distance(transform.position, Player.position);

    void Awake()
    {
        _enemy = GetComponent<Enemy>();
        Flight = new FlightBody(GetComponent<Rigidbody>(), FLIGHT_STATS);
    }

    // 追う相手は、作られた直後(Awake の後)に渡される
    void Start()
    {
        Player = _enemy.Target.transform;
        PlayerBody = _enemy.Target.GetComponent<Rigidbody>();
        Area = _enemy.Area;
    }

    void FixedUpdate()
    {
        if (_enemy.IsLeaving)
        {
            CheckLeft();
        }

        Vector3 wantedDir = _enemy.IsLeaving ? AwayFromPlayer() : DecideDirection();
        // 地形を避けるのは最後。他の機体と間を空けた結果、島へ向かってしまうのを防ぐ
        Vector3 dir = AvoidObstacles(KeepAwayFromPlanes(wantedDir));
        Vector3 angles = Quaternion.LookRotation(dir).eulerAngles;
        // 行きたい向きが空いていても、今の向きの先に地形があれば、曲がりきる前にぶつかる。
        // 遅いほど小さく曲がれるので、減速する
        float wantedThrottle = _enemy.IsLeaving ? 1f : DecideThrottle();
        float throttle = FindFreeDistance(transform.position, Flight.Heading) < LOOK_AHEAD ? -1f : wantedThrottle;
        Flight.Fly(Mathf.DeltaAngle(0f, angles.x), angles.y, throttle, Time.fixedDeltaTime);
    }

    /// <summary>行きたい向き(長さ 1)。物理の更新のたびに呼ばれる。</summary>
    protected abstract Vector3 DecideDirection();

    /// <summary>行く手に地形がないときの加減速。1 で加速、-1 で減速。</summary>
    protected abstract float DecideThrottle();

    private void CheckLeft()
    {
        _leaveTime += Time.fixedDeltaTime;
        if (PlayerDistance >= LEAVE_DISTANCE || _leaveTime >= MAX_LEAVE_TIME)
        {
            _enemy.Vanish();
        }
    }

    private Vector3 AwayFromPlayer()
    {
        Vector3 away = transform.position - Player.position;
        away.y = 0f;
        return (away.normalized + Vector3.up * LEAVE_CLIMB).normalized;
    }

    // 同じプレイヤーを目指して集まるので、間を空けさせないとぶつかり合う
    private Vector3 KeepAwayFromPlanes(Vector3 a_dir)
    {
        Vector3 dir = a_dir + PushFrom(Player.position);
        foreach (Enemy ally in _enemy.Allies)
        {
            if (ally != _enemy)
            {
                dir += PushFrom(ally.transform.position);
            }
        }
        // 追う力と離れる力がちょうど打ち消し合うと、向きが決まらない
        return dir == Vector3.zero ? a_dir : dir.normalized;
    }

    // 近いほど強く、相手と反対の向きへ押す力
    private Vector3 PushFrom(Vector3 a_planePos)
    {
        Vector3 fromPlane = transform.position - a_planePos;
        float closeness = Mathf.Clamp01(1f - fromPlane.magnitude / PLANE_DISTANCE);
        return fromPlane.normalized * (closeness * PLANE_AVOID_STRENGTH);
    }

    private Vector3 AvoidObstacles(Vector3 a_dir)
    {
        Vector3 wantedDir = LimitPitch(a_dir);
        float distance = FindPathDistance(wantedDir);
        if (distance >= LOOK_AHEAD)
        {
            _isAvoiding = false;
            return wantedDir;
        }

        if (_isAvoiding)
        {
            distance = FindPathDistance(_avoidDir);
        }
        else
        {
            _isAvoiding = true;
            _avoidDir = wantedDir;
        }
        if (distance < LOOK_AHEAD)
        {
            _avoidDir = FindClearDirection(wantedDir, _avoidDir, distance);
        }
        return _avoidDir;
    }

    // a_wantedDir に近い順に探し、空いている向きを返す。
    // 木や遺跡に囲まれると、どの向きもふさがっていることがある。そのときは、一番先まで空いている向きへ抜ける
    private Vector3 FindClearDirection(Vector3 a_wantedDir, Vector3 a_currentDir, float a_currentDistance)
    {
        Vector3 bestDir = a_currentDir;
        // 少し良いだけの向きへそのつど乗り換えると、右と左を行き来して、機首がどちらへも回らなくなる
        float bestDistance = a_currentDistance + MIN_GAIN;
        Quaternion baseRot = Quaternion.LookRotation(a_wantedDir);
        foreach (float angle in AVOID_ANGLES)
        {
            for (int i = 0; i < AVOID_DIRECTIONS; i++)
            {
                float roll = 360f * i / AVOID_DIRECTIONS;
                Vector3 dir = LimitPitch(baseRot * Quaternion.Euler(0f, 0f, roll) * Quaternion.Euler(0f, angle, 0f) * Vector3.forward);
                float distance = FindPathDistance(dir);
                if (distance >= LOOK_AHEAD)
                {
                    return dir;
                }
                if (distance > bestDistance)
                {
                    bestDistance = distance;
                    bestDir = dir;
                }
            }
        }
        return bestDir;
    }

    // 機首を向けられない急な上り下りを候補にすると、空いていると思って進んだ先でぶつかる
    private Vector3 LimitPitch(Vector3 a_dir)
    {
        Vector3 angles = Quaternion.LookRotation(a_dir).eulerAngles;
        float pitch = Mathf.Clamp(Mathf.DeltaAngle(0f, angles.x), -FLIGHT_STATS.MaxPitch, FLIGHT_STATS.MaxPitch);
        return Quaternion.Euler(pitch, angles.y, 0f) * Vector3.forward;
    }

    // a_dir へ曲がって、そのまま飛んだとき、地形にぶつかるまでの距離(m)。ぶつからなければ LOOK_AHEAD 以上。
    // 今の場所から a_dir の先だけを調べると、曲がっている間に進む分(遅い爆撃機では数十m)ずれて、脇の岩にぶつかる
    private float FindPathDistance(Vector3 a_dir)
    {
        Vector3 turn = Flight.PredictTurn(a_dir);
        float turnDistance = turn.magnitude;
        // すでに触れそうな所にある地形は、曲がっている間は避けようがない。見ると、離れる向きまで全部ふさがっていることになる
        float freeDistance = FindFreeDistance(transform.position, turn.normalized, a_ignoresNear: true);
        if (freeDistance < Mathf.Min(turnDistance, LOOK_AHEAD))
        {
            return freeDistance;
        }
        return turnDistance + FindFreeDistance(transform.position + turn, a_dir);
    }

    // a_from から a_dir へまっすぐ飛んだとき、地形にぶつかるまでの距離(m)。ぶつからなければ LOOK_AHEAD
    private float FindFreeDistance(Vector3 a_from, Vector3 a_dir, bool a_ignoresNear = false)
    {
        // 一番手前の1つだけを調べると、前を飛ぶ機体の陰にある島を見逃すので、道筋にある物を全部調べる
        // 飛べる範囲の端の透明な壁(Ignore Raycast レイヤー)も避けるので、全レイヤーを調べる
        int count = Physics.SphereCastNonAlloc(a_from, CLEARANCE, a_dir, _hits, LOOK_AHEAD,
            Physics.AllLayers, QueryTriggerInteraction.Ignore);
        float distance = LOOK_AHEAD;
        for (int i = 0; i < count; i++)
        {
            RaycastHit hit = _hits[i];
            // Rigidbody を持つのは飛んでいる機体。すぐ動くので、ここで避けるのは地形だけにする
            if (hit.rigidbody != null)
            {
                continue;
            }
            // CLEARANCE の内側にある地形は、どの向きを調べても距離 0 で当たったことになる
            bool isInTheWay = hit.distance > 0f || (!a_ignoresNear && !IsMovingAway(a_from, a_dir, hit.collider));
            if (isInTheWay)
            {
                distance = Mathf.Min(distance, hit.distance);
            }
        }
        return distance;
    }

    // すぐ近くの地形から遠ざかる向きか。面と平行な向きも認めると、翼をこすりながら飛び続ける
    private static bool IsMovingAway(Vector3 a_from, Vector3 a_dir, Collider a_ground)
    {
        Vector3 away = a_from - a_ground.ClosestPoint(a_from);
        return Vector3.Dot(away.normalized, a_dir) >= MIN_AWAY;
    }
}
