using System.Collections;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

/// <summary>
/// 出撃準備で、パーツを付け替える動き。古いパーツを外して飛ばし、新しいパーツを滑り込ませて、
/// 付ける音の「ガッ」で当て、「チャッ」ではめる。
/// </summary>
[RequireComponent(typeof(PlaneAssembler))]
public class PartSwap : MonoBehaviour
{
    [Header("付ける音")]
    [SerializeField] private SoundData LOCK_SOUND;
    [Tooltip("音が始まってから「ガッ」と当たるまでの時間(秒)。音を差し替えたら合わせ直す")]
    [SerializeField, Min(0f)] private float CONTACT_TIME = 0.045f;
    [Tooltip("音が始まってから「チャッ」とはまるまでの時間(秒)。音を差し替えたら合わせ直す")]
    [SerializeField, Min(0f)] private float LATCH_TIME = 0.182f;
    [Tooltip("重さ 0 のパーツを付ける音の高さ(倍率)")]
    [SerializeField, Range(0.5f, 2f)] private float LIGHT_PITCH = 1.14f;
    [Tooltip("一番重いパーツを付ける音の高さ(倍率)。低いほど、重い物がはまったように聞こえる")]
    [SerializeField, Range(0.5f, 2f)] private float HEAVY_PITCH = 0.84f;

    [Header("付ける動き")]
    [Tooltip("滑り込んでから、当たるまでの時間(秒)。どこから滑り込むかは PartCatalog で場所ごとに決める")]
    [SerializeField, Min(0.05f)] private float SLIDE_TIME = 0.2f;
    [Tooltip("「ガッ」と当たった所で残す隙間(m)。「チャッ」でなくなる")]
    [SerializeField, Min(0f)] private float GAP = 0.09f;
    [Tooltip("はまった瞬間に散る火花")]
    [SerializeField] private ParticleSystem LATCH_EFFECT;

    [Header("外す動き")]
    [Tooltip("外れたパーツが飛び出す速さ(m/秒)")]
    [SerializeField, Min(0f)] private float EJECT_SPEED = 6.5f;
    [Tooltip("外れたパーツが消えるまでの時間(秒)")]
    [SerializeField, Min(0.05f)] private float EJECT_TIME = 0.5f;

    [Header("機体の揺れ")]
    [Tooltip("一番重いパーツがはまったときに、機体が押される幅(m)")]
    [SerializeField, Min(0f)] private float SHAKE_SIZE = 0.16f;
    [Tooltip("一番低い音と、一番大きい揺れにする重さ")]
    [SerializeField, Min(1)] private int HEAVY_WEIGHT = 4;

    // 付いているパーツを選び直したときは、少しだけ抜いてはめ直す(滑り込む距離に対する割合)
    private const float REFIT_PATH = 0.25f;
    // 何もない所に急に現れて見えないよう、小さい所から始める
    private const float APPEAR_SCALE = 0.35f;
    // 当たったときの揺れ。はまったときを 1 とする
    private const float CONTACT_SHAKE = 0.45f;
    // 一番軽いパーツの揺れ。一番重いパーツを 1 とする
    private const float LIGHT_SHAKE = 0.35f;
    // 揺れの細かさ(1秒に揺れる回数)と、収まる速さ、長さ(秒)
    private const float SHAKE_RATE = 7f;
    private const float SHAKE_DAMPING = 8f;
    private const float SHAKE_TIME = 0.6f;
    // 外れたパーツが外側へ跳ねる強さ。抜ける向きを 1 とする
    private const float EJECT_SIDE = 1.6f;
    // 機体の中心からこの幅(m)までに付くパーツ(エンジン・装甲)は、左右どちらが外側か決まらない
    private const float CENTER_WIDTH = 0.3f;
    // 外れたパーツの回る速さ(度/秒)
    private const float EJECT_SPIN = 420f;

    private readonly Dictionary<int, Coroutine> _fittings = new();
    private PlaneAssembler _plane;
    private Vector3 _restPos;
    private Coroutine _shaking;

    void Awake()
    {
        _plane = GetComponent<PlaneAssembler>();
        _restPos = transform.localPosition;
    }

    /// <summary>a_slot のパーツを a_part に替える。組み合わせはすぐに変わり、見た目が後から追いつく。</summary>
    public void Swap(int a_slot, PartData a_part)
    {
        // 前の動きの途中で選び直しても、付きかけのパーツが古いパーツとして外れていく
        if (_fittings.Remove(a_slot, out Coroutine fitting) && fitting != null)
        {
            StopCoroutine(fitting);
        }

        bool isRefit = _plane.Loadout.Get(a_slot) == a_part;
        Vector3 from = _plane.Catalog.Slots[a_slot].SlideFrom;
        _plane.Loadout.Set(a_slot, a_part);
        if (!isRefit)
        {
            foreach (GameObject old in _plane.Detach(a_slot))
            {
                StartCoroutine(Eject(old.transform, CalcEjectDir(old.transform.position, transform.TransformDirection(from.normalized))));
            }
        }

        IReadOnlyList<GameObject> parts = _plane.Mount(a_slot);
        if (a_part.HasModel)
        {
            _fittings[a_slot] = StartCoroutine(Fit(parts, from * (isRefit ? REFIT_PATH : 1f), (float)a_part.Weight / HEAVY_WEIGHT));
        }
    }

    private IEnumerator Fit(IReadOnlyList<GameObject> a_parts, Vector3 a_from, float a_heaviness)
    {
        Slide[] slides = a_parts.Select(a_part => new Slide(a_part.transform, transform.TransformVector(a_from))).ToArray();
        Vector3 pushDir = -a_from.normalized;
        float shake = Mathf.Lerp(LIGHT_SHAKE, 1f, a_heaviness) * SHAKE_SIZE;
        float gap = Mathf.Min(GAP / a_from.magnitude, 1f);
        // 音を低くすると、音の中の「ガッ」と「チャッ」の間も延びる
        float pitch = Mathf.Lerp(LIGHT_PITCH, HEAVY_PITCH, a_heaviness);
        float soundStart = SLIDE_TIME - CONTACT_TIME / pitch;

        float time = 0f;
        bool isSounded = false;
        while (time < SLIDE_TIME)
        {
            // だんだん速くして、勢いよく当てる
            float progress = time / SLIDE_TIME;
            Place(slides, Mathf.Lerp(1f, gap, progress * progress), Mathf.Lerp(APPEAR_SCALE, 1f, progress * 2f));
            if (!isSounded && time >= soundStart)
            {
                isSounded = true;
                SoundPlayer.Play(LOCK_SOUND, transform.position, pitch);
            }
            yield return null;
            time += Time.deltaTime;
        }

        Place(slides, gap, 1f);
        Push(pushDir, shake * CONTACT_SHAKE);
        while (time < soundStart + LATCH_TIME / pitch)
        {
            yield return null;
            time += Time.deltaTime;
        }

        Place(slides, 0f, 1f);
        Push(pushDir, shake);
        foreach (GameObject part in a_parts)
        {
            Flash(part);
        }
    }

    private static void Place(Slide[] a_slides, float a_distance, float a_scale)
    {
        foreach (Slide slide in a_slides)
        {
            slide.Place(a_distance, a_scale);
        }
    }

    private void Flash(GameObject a_part)
    {
        Renderer[] renderers = a_part.GetComponentsInChildren<MeshRenderer>();
        Bounds bounds = renderers[0].bounds;
        foreach (Renderer renderer in renderers)
        {
            bounds.Encapsulate(renderer.bounds);
        }

        ParticleSystem effect = Instantiate(LATCH_EFFECT, bounds.center, Quaternion.identity);
        foreach (ParticleSystem particles in effect.GetComponentsInChildren<ParticleSystem>())
        {
            // 装甲のように機体を包むパーツでは、真ん中から出すと機体に隠れる。パーツを囲む大きさに広げる
            ParticleSystem.ShapeModule shape = particles.shape;
            shape.scale = bounds.extents;
        }
    }

    // 入ってくるパーツと同じ道を戻すと、2つが重なって見える。抜けながら、機体の外側へ跳ねさせる
    private Vector3 CalcEjectDir(Vector3 a_pos, Vector3 a_backDir)
    {
        Vector3 side = Vector3.ProjectOnPlane(a_pos - transform.position, a_backDir);
        if (side.magnitude < CENTER_WIDTH)
        {
            side = Vector3.ProjectOnPlane(transform.up + transform.forward, a_backDir);
        }
        return (a_backDir + side.normalized * EJECT_SIDE).normalized;
    }

    private IEnumerator Eject(Transform a_part, Vector3 a_dir)
    {
        Vector3 velocity = a_dir * EJECT_SPEED;
        Vector3 spinAxis = Random.onUnitSphere;
        Vector3 scale = a_part.localScale;
        for (float time = 0f; time < EJECT_TIME; time += Time.deltaTime)
        {
            velocity += Physics.gravity * Time.deltaTime;
            a_part.position += velocity * Time.deltaTime;
            a_part.Rotate(spinAxis, EJECT_SPIN * Time.deltaTime, Space.World);
            float progress = time / EJECT_TIME;
            a_part.localScale = scale * (1f - progress * progress);
            yield return null;
        }
        Destroy(a_part.gameObject);
    }

    // a_dir は機体から見た向き
    private void Push(Vector3 a_dir, float a_size)
    {
        if (_shaking != null)
        {
            StopCoroutine(_shaking);
        }
        _shaking = StartCoroutine(Shake(transform.localRotation * a_dir * a_size));
    }

    private IEnumerator Shake(Vector3 a_size)
    {
        for (float time = 0f; time < SHAKE_TIME; time += Time.deltaTime)
        {
            float wave = Mathf.Exp(-SHAKE_DAMPING * time) * Mathf.Sin(time * SHAKE_RATE * 2f * Mathf.PI);
            transform.localPosition = _restPos + a_size * wave;
            yield return null;
        }
        transform.localPosition = _restPos;
    }

    // 滑り込むパーツ1つ。左右に付ける場所では2つが同時に動く
    private readonly struct Slide
    {
        private readonly Transform _part;
        private readonly Vector3 _restPos;
        private readonly Vector3 _restScale;
        private readonly Vector3 _path;

        public Slide(Transform a_part, Vector3 a_worldPath)
        {
            _part = a_part;
            _restPos = a_part.localPosition;
            _restScale = a_part.localScale;
            _path = a_part.parent.InverseTransformVector(a_worldPath);
        }

        // a_distance は、はまった所を 0、滑り込み始める所を 1 とする
        public void Place(float a_distance, float a_scale)
        {
            _part.localPosition = _restPos + _path * a_distance;
            _part.localScale = _restScale * a_scale;
        }
    }
}
