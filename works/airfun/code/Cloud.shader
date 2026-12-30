// 近くを飛ぶ丸い雲。空の画像に描いてある遠くの雲も、このシェーダーで描いている(SkyPainter)。
//
// 不透明な「芯」に、縁へ行くほど透ける「殻」をかぶせる。
// 縁だけを透かした1枚の面だと、手前の丸みの縁から空がのぞいて、雲の中に輪郭線が出てしまうため。
Shader "AirFun/Cloud"
{
    Properties
    {
        [MainColor] _LitColor("日の当たる所の色", Color) = (1.0, 0.99, 0.97, 1.0)
        _ShadeColor("影の色", Color) = (0.60, 0.73, 0.94, 1.0)
        _SunThrough("太陽の方を見たとき、縁が明るく透ける強さ", Range(0, 2)) = 0.3

        [Space(12)]
        _ShellDepth("縁の柔らかい層の厚み(m)", Range(0, 200)) = 1.8
        _EdgeSoftness("縁の柔らかさ", Range(0.01, 1)) = 0.42
        _EdgeNoise("縁の乱れ", Range(0, 1)) = 0.5
        _NoiseSize("乱れの大きさ(m)", Range(0.1, 400)) = 3.0

        [Space(12)]
        _WobbleHeight("輪郭が膨らんだり縮んだりする量(m)", Range(0, 5)) = 0.7
        _WobbleSize("膨らみの大きさ(m)", Range(1, 100)) = 14.0
        _WobbleSpeed("膨らみの動く速さ", Range(0, 3)) = 0.45

        [Space(12)]
        _FadeStart("カメラからこの距離(m)より近いと見えない", Range(0, 100)) = 6.0
        _FadeEnd("カメラからこの距離(m)で元の濃さになる", Range(0.1, 200)) = 42.0
        _MistAlpha("雲の中にいるときのもやの濃さ", Range(0, 1)) = 0.45
    }

    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" "RenderType" = "Transparent" "Queue" = "Transparent-10" "IgnoreProjector" = "True" }

        HLSLINCLUDE
        #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
        #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Lighting.hlsl"
        #include "Assets/Materials/Sky/AirTint.hlsl"

        CBUFFER_START(UnityPerMaterial)
            half4 _LitColor;
            half4 _ShadeColor;
            half _SunThrough;
            float _ShellDepth;
            half _EdgeSoftness;
            half _EdgeNoise;
            float _NoiseSize;
            float _WobbleHeight;
            float _WobbleSize;
            float _WobbleSpeed;
            float _FadeStart;
            float _FadeEnd;
            half _MistAlpha;
        CBUFFER_END

        // 影の側にも、丸みが分かるだけの明るさの差を残す幅
        static const half LIGHT_LOW = -0.60;
        static const half LIGHT_HIGH = 0.85;
        // 雲の底を暗くする強さ
        static const half BOTTOM_SHADE = 0.30;
        // 丸みの縁を暗くする強さ。日の当たる側が真っ白につぶれず、丸の重なりが見えるようにする
        static const half CREASE_SHADE = 0.50;
        // これより薄くなった所は奥行きを書かない。書くと、薄い雲の奥の光や煙が消える
        static const half DEPTH_FADE = 0.6;
        // 近くの面を、真横から見るほど透かす幅
        static const half GRAZING_FADE = 0.35;
        // 面の向きとなめらかな法線の一致が、この間で消える
        static const half CRUSHED_LOW = 0.55;
        static const half CRUSHED_HIGH = 0.85;

        struct Attributes
        {
            float4 positionOS : POSITION;
            float3 normalOS : NORMAL;
            UNITY_VERTEX_INPUT_INSTANCE_ID
        };

        struct Varyings
        {
            float4 positionCS : SV_POSITION;
            float3 positionWS : TEXCOORD0;
            half3 normalWS : TEXCOORD1;
            half fogFactor : TEXCOORD2;
            UNITY_VERTEX_OUTPUT_STEREO
        };

        float Hash(float3 p)
        {
            p = frac(p * 0.3183099 + 0.1);
            p *= 17.0;
            return frac(p.x * p.y * p.z * (p.x + p.y + p.z));
        }

        float Noise(float3 p)
        {
            float3 i = floor(p);
            float3 f = frac(p);
            f = f * f * (3.0 - 2.0 * f);
            return lerp(
                lerp(lerp(Hash(i), Hash(i + float3(1, 0, 0)), f.x), lerp(Hash(i + float3(0, 1, 0)), Hash(i + float3(1, 1, 0)), f.x), f.y),
                lerp(lerp(Hash(i + float3(0, 0, 1)), Hash(i + float3(1, 0, 1)), f.x), lerp(Hash(i + float3(0, 1, 1)), Hash(i + float3(1, 1, 1)), f.x), f.y),
                f.z);
        }

        // grow は、面を外へ押し出す量(m)
        Varyings Inflate(Attributes input, float grow)
        {
            Varyings output;
            UNITY_SETUP_INSTANCE_ID(input);
            UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(output);
            float3 positionWS = TransformObjectToWorld(input.positionOS.xyz);
            float3 normalWS = TransformObjectToWorldNormal(input.normalOS);
            float2 phase = float2(dot(positionWS, float3(0.8, 0.5, 0.33)), dot(positionWS, float3(-0.41, 0.72, 0.55))) * (TWO_PI / _WobbleSize);
            float wobble = sin(phase.x + _Time.y * _WobbleSpeed) + sin(phase.y - _Time.y * _WobbleSpeed * 1.37);
            positionWS += normalWS * (grow + wobble * 0.5 * _WobbleHeight);
            output.positionWS = positionWS;
            output.normalWS = normalWS;
            output.positionCS = TransformWorldToHClip(positionWS);
            output.fogFactor = ComputeFogFactor(output.positionCS.z);
            return output;
        }

        // 芯は外側の面を縮めて作るので、丸の谷間では面が裏返って角が立つ。そこは描かない
        void ClipCrushed(half3 normalWS, float3 positionWS)
        {
            clip(dot(normalWS, GetWorldSpaceNormalizeViewDir(positionWS)));
        }

        half NearFade(float3 positionWS)
        {
            return smoothstep(_FadeStart, _FadeEnd, distance(_WorldSpaceCameraPos, positionWS));
        }

        // 近くでは面の1枚1枚が大きく写り、なめらかにした法線だけで縁を透かすと、面の端が鋭い破片のように残る。
        // 近くだけ、面そのものの向きでも透かす。丸の谷間で潰れた面は、なめらかな法線と向きが食い違うので、それも消す
        half SoftenNearFace(float3 positionWS, half3 normalWS, half3 viewWS)
        {
            half3 faceWS = normalize(cross(ddy(positionWS), ddx(positionWS)));
            half facing = dot(faceWS, viewWS);
            half agree = dot(faceWS, normalWS) * (facing < 0.0 ? -1.0 : 1.0);
            half soft = smoothstep(0.0, GRAZING_FADE, abs(facing)) * smoothstep(CRUSHED_LOW, CRUSHED_HIGH, agree);
            return lerp(soft, 1.0, smoothstep(_FadeEnd, _FadeEnd * 2.0, distance(_WorldSpaceCameraPos, positionWS)));
        }

        // 光の色と強さは掛けない。空の画像に描いた雲と、色をぴったりそろえるため。嵐や夜は、空と同じ色で染める
        half3 CloudColor(float3 positionWS, half3 normalWS, half3 viewWS, half fogFactor)
        {
            half3 sun = GetMainLight().direction;
            half lit = smoothstep(LIGHT_LOW, LIGHT_HIGH, dot(normalWS, sun));
            lit *= 1.0 - BOTTOM_SHADE * saturate(-normalWS.y);
            half rim = 1.0 - saturate(dot(normalWS, viewWS));
            lit *= 1.0 - CREASE_SHADE * rim * rim;
            half3 color = lerp(_ShadeColor.rgb, _LitColor.rgb, lit);
            half through = pow(saturate(dot(-viewWS, sun)), 6.0) * rim;
            color += through * _SunThrough * _LitColor.rgb;
            return MixFog(TintByAir(color, 0.0), fogFactor);
        }
        ENDHLSL

        Pass
        {
            Name "CoreDepth"
            Tags { "LightMode" = "SRPDefaultUnlit" }
            ZWrite On
            ColorMask 0
            Cull Back

            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma multi_compile_instancing

            Varyings Vert(Attributes input)
            {
                return Inflate(input, -0.5 * _ShellDepth);
            }

            half4 Frag(Varyings input) : SV_Target
            {
                clip(NearFade(input.positionWS) - DEPTH_FADE);
                ClipCrushed(input.normalWS, input.positionWS);
                return 0;
            }
            ENDHLSL
        }

        Pass
        {
            Name "Core"
            Tags { "LightMode" = "UniversalForward" }
            Blend SrcAlpha OneMinusSrcAlpha, One OneMinusSrcAlpha
            ZWrite Off
            Cull Back

            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma multi_compile_fog
            #pragma multi_compile_instancing

            Varyings Vert(Attributes input)
            {
                return Inflate(input, -0.5 * _ShellDepth);
            }

            half4 Frag(Varyings input) : SV_Target
            {
                ClipCrushed(input.normalWS, input.positionWS);
                half3 normalWS = normalize(input.normalWS);
                half3 viewWS = GetWorldSpaceNormalizeViewDir(input.positionWS);
                half fade = NearFade(input.positionWS);
                // 近くで薄くなった芯は、縁も透かす。透かさないと、面の角がそのまま見える
                half soft = smoothstep(0.0, _EdgeSoftness, dot(normalWS, viewWS)) * SoftenNearFace(input.positionWS, normalWS, viewWS);
                return half4(CloudColor(input.positionWS, normalWS, viewWS, input.fogFactor), fade * lerp(soft, 1.0, smoothstep(DEPTH_FADE, 1.0, fade)));
            }
            ENDHLSL
        }

        Pass
        {
            Name "Shell"
            Tags { "LightMode" = "UniversalForwardOnly" }
            Blend SrcAlpha OneMinusSrcAlpha, One OneMinusSrcAlpha
            ZWrite Off
            // 裏側も描く。雲の中へ入ったとき、まわりがもやに見える
            Cull Off

            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Frag
            #pragma multi_compile_fog
            #pragma multi_compile_instancing

            Varyings Vert(Attributes input)
            {
                return Inflate(input, 0.5 * _ShellDepth);
            }

            half4 Frag(Varyings input, bool isFront : SV_IsFrontFace) : SV_Target
            {
                half3 normalWS = normalize(input.normalWS);
                half3 viewWS = GetWorldSpaceNormalizeViewDir(input.positionWS);
                // もやの模様を少しずつ流し、縁がゆっくり動いて見えるようにする
                float3 drift = input.positionWS + _Time.y * _WobbleSpeed * float3(0.6, 0.25, 0.4);
                half grain = Noise(drift / _NoiseSize) * 0.65 + Noise(drift * 2.3 / _NoiseSize) * 0.35;
                normalWS = isFront ? normalWS : -normalWS;
                // 面の向きと、なめらかにした法線が食い違う所は、角が立って見えるので描かない
                half facing = saturate(dot(normalWS, viewWS));
                half edge = _EdgeNoise * grain * 0.6;
                half alpha = smoothstep(edge, edge + _EdgeSoftness, facing);
                alpha *= isFront ? 1.0 : _MistAlpha;
                half3 color = CloudColor(input.positionWS, normalWS, viewWS, input.fogFactor);
                return half4(color, alpha * NearFade(input.positionWS) * SoftenNearFace(input.positionWS, normalWS, viewWS));
            }
            ENDHLSL
        }
    }
}
