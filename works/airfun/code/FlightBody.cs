using UnityEngine;

/// <summary>
/// 機体の飛行。目標の向きへ機首を遅れて回し、機首の向きへ進み続ける。プレイヤーと敵で共有する。
/// </summary>
public class FlightBody
{
    // 1ステップで目標の向きへ回しきるための、回る速さの上限(ラジアン/秒)。
    // Rigidbody の既定値(7)のままだと、素早く傾くときに頭打ちになる
    private const float MAX_SPIN = 50f;
    // 跳ね返された勢いが弱まる速さ(m/秒を1秒でいくつ減らすか)
    private const float BOUNCE_DECAY = 80f;

    private readonly Rigidbody _rb;
    private readonly FlightStats _stats;
    // 数値を掛け終えた値で持つと、再生中に FlightStats を変えても飛び方が変わらず、飛び心地を詰められない
    private readonly float _speedScale;
    private readonly float _turnScale;

    // 向きは上下(pitch)と左右(yaw)の角度で持つ。機体の傾き(bank)と混ぜると、
    // 傾いたときに「上」の向きが変わり、操作の上下左右と機体の動きがずれるため
    private float _bank;
    private float _pitchVel;
    private float _yawVel;
    private float _bankVel;
    private Vector3 _bounce;

    /// <summary>機首の上下の角度(度)。正の値で下を向く。</summary>
    public float Pitch { get; private set; }
    /// <summary>機首の左右の角度(度)。正の値で右を向く。</summary>
    public float Yaw { get; private set; }
    /// <summary>今飛んでいる向き。目標の向きへは遅れて曲がるので、目標とは違うことが多い。</summary>
    public Vector3 Heading => Quaternion.Euler(Pitch, Yaw, 0f) * Vector3.forward;
    /// <summary>機首の向きへ進む速さ(m/秒)。跳ね返された勢いは含まない。</summary>
    public float Speed { get; private set; }
    /// <summary>前へ押してくれている風の速さ(m/秒)。向かい風なら負。</summary>
    public float TailWind { get; private set; }
    /// <summary>今の速さ。最低速度で 0、最高速度で 1。</summary>
    public float SpeedRatio => Mathf.InverseLerp(_stats.MinSpeed, MaxSpeed, Speed);

    private float CruiseSpeed => _stats.CruiseSpeed * _speedScale;
    private float MaxSpeed => _stats.MaxSpeed * _speedScale;
    private float MaxTurnSpeed => _stats.MaxTurnSpeed * _turnScale;
    private float TurnLag => _stats.TurnLag / _turnScale;

    /// <summary>a_speedScale と a_turnScale は、a_stats の速さと旋回に掛ける倍率。同じ数値の機体を、軽くしたり重くしたりする。</summary>
    public FlightBody(Rigidbody a_rb, FlightStats a_stats, float a_speedScale = 1f, float a_turnScale = 1f)
    {
        _rb = a_rb;
        _stats = a_stats;
        _speedScale = a_speedScale;
        _turnScale = a_turnScale;

        // Inspector で設定し忘れると、落下したり壁をすり抜けたりするので、飛行に必須の設定はここで決める
        _rb.useGravity = false;
        _rb.constraints = RigidbodyConstraints.None;
        _rb.maxAngularVelocity = MAX_SPIN;
        _rb.angularDamping = 0f;
        // 重心は当たり判定の形から自動で決まる。ずれていると、曲がるたびに機体の中心が振れる
        _rb.centerOfMass = Vector3.zero;
        _rb.interpolation = RigidbodyInterpolation.Interpolate;
        _rb.collisionDetectionMode = CollisionDetectionMode.ContinuousDynamic;

        Vector3 startAngles = _rb.rotation.eulerAngles;
        // eulerAngles は 0〜360 で返るので、下限・上限と比べられるように -180〜180 へ直す
        Pitch = Mathf.DeltaAngle(0f, startAngles.x);
        Yaw = startAngles.y;
        Speed = CruiseSpeed;
    }

    /// <summary>今の速さで a_dir へ曲がったとき、向き終わる場所。今の場所からのずれ(m)で返す。</summary>
    public Vector3 PredictTurn(Vector3 a_dir)
    {
        // 上下と左右は別々に、それぞれ近いほうへ回る(TurnTo)。同じ向きでも、右回りと左回りでは通る場所が違う
        Vector3 angles = Quaternion.LookRotation(a_dir).eulerAngles;
        float pitchTurn = Mathf.DeltaAngle(Pitch, angles.x);
        float yawTurn = Mathf.DeltaAngle(Yaw, angles.y);
        float turn = Mathf.Max(Mathf.Abs(pitchTurn), Mathf.Abs(yawTurn));
        float arc = Speed * (turn / MaxTurnSpeed + TurnLag);

        // 通り道は弧になる。始まりと終わりを結ぶ直線は、2つの向きのちょうど中間を向き、弧より短い
        float half = turn * 0.5f * Mathf.Deg2Rad;
        float distance = half > 0f ? arc * Mathf.Sin(half) / half : arc;
        return Quaternion.Euler(Pitch + pitchTurn * 0.5f, Yaw + yawTurn * 0.5f, 0f) * Vector3.forward * distance;
    }

    /// <summary>機体を1ステップ進める。FixedUpdate から呼ぶ。a_throttle は 1 で加速、-1 で減速。</summary>
    public void Fly(float a_targetPitch, float a_targetYaw, float a_throttle, float a_deltaTime)
    {
        TurnTo(a_targetPitch, a_targetYaw, a_deltaTime);
        ChangeSpeed(a_throttle, a_deltaTime);

        Quaternion heading = Quaternion.Euler(Pitch, Yaw, 0f);
        SpinTo(heading * Quaternion.Euler(0f, 0f, _bank), a_deltaTime);
        Vector3 forward = heading * Vector3.forward;
        Vector3 wind = WindSource.Total(_rb.position);
        TailWind = Vector3.Dot(wind, forward);
        _rb.linearVelocity = forward * Speed + wind + _bounce;
        _bounce = Vector3.MoveTowards(_bounce, Vector3.zero, BOUNCE_DECAY * a_deltaTime);
    }

    /// <summary>ぶつかった所から a_velocity(m/秒)で押し返す。勢いはだんだん弱まり、機首の向きへの飛行に戻る。</summary>
    public void Bounce(Vector3 a_velocity)
    {
        _bounce = a_velocity;
        // 前へ進む速さが残っていると、押し返す勢いを打ち消してしまう
        Speed = _stats.MinSpeed;
    }

    private void TurnTo(float a_targetPitch, float a_targetYaw, float a_deltaTime)
    {
        Pitch = Mathf.SmoothDampAngle(Pitch, a_targetPitch, ref _pitchVel, TurnLag, MaxTurnSpeed, a_deltaTime);
        Yaw = Mathf.SmoothDampAngle(Yaw, a_targetYaw, ref _yawVel, TurnLag, MaxTurnSpeed, a_deltaTime);

        // Unity の Z 軸回転は、正の値で左に傾く。曲がる側へ傾けるので符号を反転する
        float targetBank = -_yawVel / MaxTurnSpeed * _stats.MaxBank;
        _bank = Mathf.SmoothDamp(_bank, targetBank, ref _bankVel, _stats.BankLag, Mathf.Infinity, a_deltaTime);
    }

    private void ChangeSpeed(float a_throttle, float a_deltaTime)
    {
        float limitSpeed = a_throttle > 0f ? MaxSpeed : _stats.MinSpeed;
        float targetSpeed = Mathf.Lerp(CruiseSpeed, limitSpeed, Mathf.Abs(a_throttle));
        Speed = Mathf.MoveTowards(Speed, targetSpeed, _stats.Accel * _speedScale * a_deltaTime);
    }

    // MoveRotation だと向きに描画の補間が効かず、物理の更新のたびにカクついて見える(実測済み)。
    // 角速度で回せば補間が効く。衝突で向きが乱れても、毎回今の向きとの差から求めるので元に戻る
    private void SpinTo(Quaternion a_targetRot, float a_deltaTime)
    {
        Quaternion delta = a_targetRot * Quaternion.Inverse(_rb.rotation);
        delta.ToAngleAxis(out float angle, out Vector3 axis);
        // 0〜360 で返るので、180 を超えたら逆回りの近いほうで回す
        float shortAngle = Mathf.DeltaAngle(0f, angle);
        _rb.angularVelocity = axis * (shortAngle * Mathf.Deg2Rad / a_deltaTime);
    }
}
