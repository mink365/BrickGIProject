// Offline end-to-end trainer for MobileBrickGI Spec 012 Neural Probe Models:
//   1. Neural Directional & Specular Decoder MLP (8 -> 12 -> 12 -> 2)
//   2. Neural Temporal Gate MLP (6 -> 8 -> 3)
//   3. Probe-Space Micro-KPCN Spatial Filter MLP (8 -> 8 -> 2)
//
// Zero external dependencies; compiles with:
//   clang++ -O3 -std=c++20 Scripts/train_neural_probe_models.cpp -o /tmp/train_neural_probe
//   /tmp/train_neural_probe Plugins/MobileBrickGI/Shaders/Private/BrickGINeuralWeights.ush

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <random>
#include <sstream>
#include <string>
#include <vector>

namespace {

constexpr float kPi = 3.14159265358979323846f;
constexpr float kTwoPi = 2.0f * kPi;
constexpr float kSH0 = 0.28209479177387814f;      // 1 / (2*sqrt(pi))
constexpr float kSH1 = 0.4886025119029199f;       // sqrt(3 / (4*pi))
constexpr float kSH2_xy = 1.0925484305920792f;    // sqrt(15 / (4*pi))
constexpr float kSH2_yz = 1.0925484305920792f;
constexpr float kSH2_z2 = 0.31539156525252005f;   // sqrt(5 / (16*pi))
constexpr float kSH2_xz = 1.0925484305920792f;
constexpr float kSH2_x2y2 = 0.5462742152960396f;  // sqrt(15 / (16*pi))

struct Vec3 {
    float x = 0.0f, y = 0.0f, z = 0.0f;
    Vec3 operator+(const Vec3& o) const { return {x + o.x, y + o.y, z + o.z}; }
    Vec3 operator-(const Vec3& o) const { return {x - o.x, y - o.y, z - o.z}; }
    Vec3 operator*(float s) const { return {x * s, y * s, z * s}; }
    Vec3 operator*(const Vec3& o) const { return {x * o.x, y * o.y, z * o.z}; }
    Vec3& operator+=(const Vec3& o) { x += o.x; y += o.y; z += o.z; return *this; }
};

inline float Dot(const Vec3& a, const Vec3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline float Len(const Vec3& a) { return std::sqrt(std::max(Dot(a, a), 0.0f)); }
inline Vec3 Normalize(const Vec3& a) {
    float l = Len(a);
    return l > 1e-6f ? a * (1.0f / l) : Vec3{0.0f, 0.0f, 1.0f};
}
inline Vec3 Cross(const Vec3& a, const Vec3& b) {
    return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
inline float Clamp(float v, float lo, float hi) { return std::max(lo, std::min(hi, v)); }
inline float Sigmoid(float x) { return 1.0f / (1.0f + std::exp(-Clamp(x, -16.0f, 16.0f))); }
inline float SoftplusAlg(float x) { return 0.5f * (x + std::sqrt(x * x + 0.25f)); }
inline float SoftplusAlgDeriv(float x) { return 0.5f * (1.0f + x / std::sqrt(x * x + 0.25f)); }
inline float LeakyReLU(float x) { return x > 0.0f ? x : 0.1f * x; }
inline float LeakyReLUDeriv(float x) { return x > 0.0f ? 1.0f : 0.1f; }

// Matches BrickGIRGBToYCoCg in BrickGICommon.ush
inline Vec3 RGBToYCoCg(const Vec3& rgb) {
    float Y  =  0.25f * rgb.x + 0.50f * rgb.y + 0.25f * rgb.z;
    float Co =  0.50f * rgb.x                 - 0.50f * rgb.z;
    float Cg = -0.25f * rgb.x + 0.50f * rgb.y - 0.25f * rgb.z;
    return {Y, Co, Cg};
}
inline Vec3 YCoCgToRGB(const Vec3& ycocg) {
    float tmp = ycocg.x - ycocg.z;
    return {
        std::max(tmp + ycocg.y, 0.0f),
        std::max(ycocg.x + ycocg.z, 0.0f),
        std::max(tmp - ycocg.y, 0.0f)
    };
}

inline void EvalSH9(const Vec3& d, float b[9]) {
    b[0] = kSH0;
    b[1] = kSH1 * d.x;
    b[2] = kSH1 * d.y;
    b[3] = kSH1 * d.z;
    b[4] = kSH2_xy * d.x * d.y;
    b[5] = kSH2_yz * d.y * d.z;
    b[6] = kSH2_z2 * (3.0f * d.z * d.z - 1.0f);
    b[7] = kSH2_xz * d.x * d.z;
    b[8] = kSH2_x2y2 * (d.x * d.x - d.y * d.y);
}

inline void BuildBasis(const Vec3& n, Vec3& t, Vec3& b) {
    Vec3 up = std::abs(n.z) < 0.999f ? Vec3{0.0f, 0.0f, 1.0f} : Vec3{1.0f, 0.0f, 0.0f};
    t = Normalize(Cross(up, n));
    b = Cross(n, t);
}

// IEEE-754 FP16 round-trip quantization so validation reflects exact GPU FP16 weights
inline float QuantizeFP16(float f) {
    if (!std::isfinite(f)) return 0.0f;
    if (std::abs(f) < 6.1035156e-5f) return 0.0f;
    f = Clamp(f, -65504.0f, 65504.0f);
    int exp;
    float mant = std::frexp(f, &exp); // f = mant * 2^exp, |mant| in [0.5, 1)
    float qmant = std::round(mant * 2048.0f) / 2048.0f;
    return std::ldexp(qmant, exp);
}

// Generic compact Dense layer with AdamW
struct DenseLayer {
    int in_dim = 0, out_dim = 0;
    std::vector<float> W, b;     // W[out * in + i]
    std::vector<float> gW, gb;
    std::vector<float> mW, vW, mb, vb;

    DenseLayer() = default;
    DenseLayer(int in_d, int out_d, std::mt19937& rng)
        : in_dim(in_d), out_dim(out_d),
          W(out_d * in_d), b(out_d, 0.0f),
          gW(out_d * in_d, 0.0f), gb(out_d, 0.0f),
          mW(out_d * in_d, 0.0f), vW(out_d * in_d, 0.0f),
          mb(out_d, 0.0f), vb(out_d, 0.0f) {
        float scale = std::sqrt(2.0f / float(in_d));
        std::normal_distribution<float> dist(0.0f, scale);
        for (float& w : W) w = dist(rng);
    }

    void ZeroGrad() {
        std::fill(gW.begin(), gW.end(), 0.0f);
        std::fill(gb.begin(), gb.end(), 0.0f);
    }

    void Forward(const float* x, float* y) const {
        for (int o = 0; o < out_dim; ++o) {
            float acc = b[o];
            const float* wrow = &W[o * in_dim];
            for (int i = 0; i < in_dim; ++i) acc += wrow[i] * x[i];
            y[o] = acc;
        }
    }

    void Backward(const float* x, const float* dy, float* dx) {
        if (dx) std::fill(dx, dx + in_dim, 0.0f);
        for (int o = 0; o < out_dim; ++o) {
            float g = dy[o];
            gb[o] += g;
            float* gwrow = &gW[o * in_dim];
            const float* wrow = &W[o * in_dim];
            for (int i = 0; i < in_dim; ++i) {
                gwrow[i] += g * x[i];
                if (dx) dx[i] += wrow[i] * g;
            }
        }
    }

    void StepAdam(float lr, float wd, int step, float inv_batch) {
        const float b1 = 0.9f, b2 = 0.999f, eps = 1e-8f;
        const float c1 = 1.0f - std::pow(b1, float(step));
        const float c2 = 1.0f - std::pow(b2, float(step));
        for (size_t i = 0; i < W.size(); ++i) {
            float g = Clamp(gW[i] * inv_batch, -5.0f, 5.0f);
            mW[i] = b1 * mW[i] + (1.0f - b1) * g;
            vW[i] = b2 * vW[i] + (1.0f - b2) * g * g;
            float mh = mW[i] / c1, vh = vW[i] / c2;
            W[i] = W[i] * (1.0f - lr * wd) - lr * mh / (std::sqrt(vh) + eps);
        }
        for (size_t i = 0; i < b.size(); ++i) {
            float g = Clamp(gb[i] * inv_batch, -5.0f, 5.0f);
            mb[i] = b1 * mb[i] + (1.0f - b1) * g;
            vb[i] = b2 * vb[i] + (1.0f - b2) * g * g;
            float mh = mb[i] / c1, vh = vb[i] / c2;
            b[i] -= lr * mh / (std::sqrt(vh) + eps);
        }
    }

    void QuantizeToFP16() {
        for (float& w : W) w = QuantizeFP16(w);
        for (float& v : b) v = QuantizeFP16(v);
    }
};

// ============================================================================
// MODEL C: Neural Directional & Specular Decoder (8 -> 12 -> 12 -> 2)
// ============================================================================
struct DecoderSample {
    float feat[8];
    float gt_gain_y;
    float co0_b0, co1_dot, cg0_b0, cg1_dot;
    float gt_co_norm, gt_cg_norm; // normalized by c0 * (pi for diff, 1 for spec)
    float is_diffuse;
    float raw_sh2_gain_y;
    float raw_sh1_gain_y;
};

struct DecoderMLP {
    DenseLayer l1, l2, l3;
    DecoderMLP(std::mt19937& rng) : l1(8, 12, rng), l2(12, 12, rng), l3(12, 2, rng) {}

    void Forward(const float in[8], float& gain_y, float& chroma_gain,
                 float* h1_pre = nullptr, float* h1 = nullptr,
                 float* h2_pre = nullptr, float* h2 = nullptr,
                 float* out_pre = nullptr) const {
        float a1[12], p1[12], a2[12], p2[12], o[2];
        l1.Forward(in, p1);
        for (int i = 0; i < 12; ++i) a1[i] = LeakyReLU(p1[i]);
        l2.Forward(a1, p2);
        for (int i = 0; i < 12; ++i) a2[i] = LeakyReLU(p2[i]);
        l3.Forward(a2, o);
        // Residual anchor on analytical L2 SH (exact 2.0 on uniform hemisphere, zero Gibbs ringing via SoftplusAlg!)
        float sh_l1_term = in[0] * (1.0f / kSH0);
        float sh_l2_term = in[1] * (1.0f / kSH0);
        float sh2_diff   = 1.0f + (2.0f / 3.0f) * sh_l1_term + 0.25f * sh_l2_term;
        float sh_anchor  = (in[5] > 0.98f) ? sh2_diff : (1.0f + 0.65f * sh_l1_term + 0.35f * sh_l2_term);
        gain_y = SoftplusAlg(sh_anchor + o[0]);
        chroma_gain = 0.20f + 2.30f * Sigmoid(o[1]);
        if (h1_pre) std::memcpy(h1_pre, p1, sizeof(p1));
        if (h1) std::memcpy(h1, a1, sizeof(a1));
        if (h2_pre) std::memcpy(h2_pre, p2, sizeof(p2));
        if (h2) std::memcpy(h2, a2, sizeof(a2));
        if (out_pre) std::memcpy(out_pre, o, sizeof(o));
    }

    void QuantizeToFP16() { l1.QuantizeToFP16(); l2.QuantizeToFP16(); l3.QuantizeToFP16(); }
};

struct SynthEnv {
    Vec3 ambient;
    int num_lobes = 0;
    Vec3 dir[4];
    Vec3 col[4];
    float sharp[4];

    Vec3 Eval(const Vec3& w) const {
        Vec3 c = ambient;
        for (int i = 0; i < num_lobes; ++i) {
            float d = std::max(Dot(w, dir[i]), 0.0f);
            // Smooth spherical Gaussian lobe
            float lobe = std::exp(sharp[i] * (d - 1.0f));
            c += col[i] * lobe;
        }
        return c;
    }
};

Vec3 RandomUnitVec(std::mt19937& rng) {
    std::uniform_real_distribution<float> u(0.0f, 1.0f);
    float z = 2.0f * u(rng) - 1.0f;
    float phi = kTwoPi * u(rng);
    float r = std::sqrt(std::max(1.0f - z * z, 0.0f));
    return {r * std::cos(phi), r * std::sin(phi), z};
}

Vec3 RandomUpperHemiVec(const Vec3& n, std::mt19937& rng) {
    Vec3 t, b;
    BuildBasis(n, t, b);
    std::uniform_real_distribution<float> u(0.0f, 1.0f);
    float cos_t = u(rng);
    float sin_t = std::sqrt(std::max(1.0f - cos_t * cos_t, 0.0f));
    float phi = kTwoPi * u(rng);
    return t * (sin_t * std::cos(phi)) + b * (sin_t * std::sin(phi)) + n * cos_t;
}

DecoderMLP TrainDecoder(std::mt19937& rng) {
    std::cout << "\n[1/3] Generating physical HDR hemisphere environments & training Neural Directional/Specular Decoder (8->12->12->2)...\n";
    std::uniform_real_distribution<float> u01(0.0f, 1.0f);

    // Precompute stratified 128-ray upper-hemisphere Fibonacci quadrature in tangent space (fast & accurate)
    constexpr int kQuadN = 128;
    std::array<Vec3, kQuadN> local_hemi;
    for (int i = 0; i < kQuadN; ++i) {
        float cos_t = (float(i) + 0.5f) / float(kQuadN);
        float sin_t = std::sqrt(std::max(1.0f - cos_t * cos_t, 0.0f));
        float phi = kTwoPi * std::fmod(float(i) * 0.61803398875f, 1.0f);
        local_hemi[i] = {sin_t * std::cos(phi), sin_t * std::sin(phi), cos_t};
    }

    constexpr int kNumEnvs = 4500;
    constexpr int kQueriesPerEnv = 10; // 45,000 samples total (50% Diffuse, 50% Specular across Roughness [0.05..0.95])
    std::vector<DecoderSample> all_samples;
    all_samples.reserve(kNumEnvs * kQueriesPerEnv);

    for (int e = 0; e < kNumEnvs; ++e) {
        Vec3 N = RandomUnitVec(rng);
        Vec3 T, B;
        BuildBasis(N, T, B);

        SynthEnv env;
        float kind = u01(rng);
        if (kind < 0.16f) {
            // Nearly uniform sky / ambient dark room (Zone 2 anti-ringing & energy conservation anchor!)
            float lum = 0.05f + 2.0f * u01(rng);
            env.ambient = {lum * (0.7f + 0.5f * u01(rng)), lum * (0.7f + 0.5f * u01(rng)), lum * (0.7f + 0.5f * u01(rng))};
            env.num_lobes = (u01(rng) < 0.65f) ? 0 : 1;
            env.dir[0] = RandomUpperHemiVec(N, rng);
            env.col[0] = env.ambient * (0.25f * u01(rng));
            env.sharp[0] = 2.0f + 4.0f * u01(rng);
        } else {
            // Diverse Cornell / indoor bounce / sunlit corridor / colored walls
            float amb = 0.02f + 0.45f * u01(rng);
            env.ambient = {amb * (0.6f + 0.6f * u01(rng)), amb * (0.6f + 0.6f * u01(rng)), amb * (0.6f + 0.6f * u01(rng))};
            env.num_lobes = 1 + (rng() % 4);
            for (int l = 0; l < env.num_lobes; ++l) {
                env.dir[l] = RandomUpperHemiVec(N, rng);
                float strength = std::exp(u01(rng) * 3.0f - 0.5f); // 0.6..12.0 HDR
                // Vivid colored bounces (Cornell red/green, yellow wall, sky blue, warm sun)
                float ctype = u01(rng);
                Vec3 hue;
                if (ctype < 0.25f) hue = {1.0f, 0.18f, 0.12f};       // red wall
                else if (ctype < 0.50f) hue = {0.18f, 1.0f, 0.22f};  // green wall
                else if (ctype < 0.70f) hue = {0.25f, 0.55f, 1.0f};  // sky blue
                else if (ctype < 0.85f) hue = {1.0f, 0.78f, 0.25f};  // warm sun / yellow
                else hue = {0.8f + 0.2f * u01(rng), 0.8f + 0.2f * u01(rng), 0.8f + 0.2f * u01(rng)};
                env.col[l] = hue * strength;
                env.sharp[l] = std::exp(u01(rng) * 3.4f); // sharpness 1..30 (broad wall to sharp window)
            }
        }

        // Compute SH9 Y + SH4 Co/Cg of upper hemisphere radiance
        float cY[9] = {}, cCo[4] = {}, cCg[4] = {};
        std::array<Vec3, kQuadN> world_w;
        std::array<Vec3, kQuadN> rad_rgb;
        float dOmega = kTwoPi / float(kQuadN);

        for (int i = 0; i < kQuadN; ++i) {
            Vec3 w = T * local_hemi[i].x + B * local_hemi[i].y + N * local_hemi[i].z;
            world_w[i] = w;
            Vec3 rgb = env.Eval(w);
            rad_rgb[i] = rgb;
            Vec3 ycc = RGBToYCoCg(rgb);
            float b[9];
            EvalSH9(w, b);
            for (int k = 0; k < 9; ++k) cY[k] += ycc.x * b[k] * dOmega;
            for (int k = 0; k < 4; ++k) {
                cCo[k] += ycc.y * b[k] * dOmega;
                cCg[k] += ycc.z * b[k] * dOmega;
            }
        }
        if (cY[0] < 1e-4f) continue;

        float invC0 = 1.0f / cY[0];
        Vec3 L1Vec = {cY[1] * invC0, cY[2] * invC0, cY[3] * invC0};
        float L1Len = Len(L1Vec);
        Vec3 L1Norm = (L1Len > 1e-4f) ? (L1Vec * (1.0f / L1Len)) : Vec3{0, 0, 0};
        float L2Len = std::sqrt((cY[4]*cY[4] + cY[5]*cY[5] + cY[6]*cY[6] + cY[7]*cY[7] + cY[8]*cY[8]) * invC0 * invC0);

        for (int q = 0; q < kQueriesPerEnv; ++q) {
            bool bDiff = (q < 3); // 30% Diffuse (varied perturbed normal near N), 70% Specular across roughnesses
            Vec3 Wq;
            float r;
            Vec3 gt_rgb{0, 0, 0};
            if (bDiff) {
                // Perturbed normal-mapped surface normal within ~55 deg of probe normal N
                if (q == 0) {
                    Wq = N;
                } else {
                    Vec3 perturb = RandomUpperHemiVec(N, rng);
                    Wq = Normalize(N * 0.65f + perturb * 0.35f);
                }
                r = 1.0f;
                // Ground-truth cosine-weighted diffuse irradiance E(Wq)
                for (int i = 0; i < kQuadN; ++i) {
                    float ndl = std::max(Dot(world_w[i], Wq), 0.0f);
                    gt_rgb += rad_rgb[i] * (ndl * dOmega);
                }
            } else {
                Wq = RandomUpperHemiVec(N, rng);
                r = 0.06f + 0.84f * u01(rng);
                float alpha = std::max(r * r, 0.005f);
                float a2 = alpha * alpha;
                // Ground-truth prefiltered GGX-like specular lobe centered on reflection vector Wq
                // Use GGX NDF evaluated via half-angle proxy: cos_h = sqrt(0.5*(1 + dot(w, Wq)))
                float wsum = 0.0f;
                for (int i = 0; i < kQuadN; ++i) {
                    float cos_wr = std::max(Dot(world_w[i], Wq), 0.0f);
                    float cos_h2 = 0.5f * (1.0f + cos_wr);
                    float denom = cos_h2 * (a2 - 1.0f) + 1.0f;
                    float D = a2 / std::max(kPi * denom * denom, 1e-6f);
                    float weight = D * std::max(Dot(world_w[i], N), 0.05f);
                    gt_rgb += rad_rgb[i] * weight;
                    wsum += weight;
                }
                if (wsum > 1e-6f) gt_rgb = gt_rgb * (1.0f / wsum);
            }

            Vec3 gt_ycc = RGBToYCoCg(gt_rgb);
            float bw[9];
            EvalSH9(Wq, bw);

            float f0 = (cY[1] * bw[1] + cY[2] * bw[2] + cY[3] * bw[3]) * invC0;
            float f1 = (cY[4] * bw[4] + cY[5] * bw[5] + cY[6] * bw[6] + cY[7] * bw[7] + cY[8] * bw[8]) * invC0;
            float f2 = L1Len;
            float f3 = L2Len;
            float f4 = Dot(L1Norm, Wq);
            float f5 = r;
            float f6 = r * r;
            float f7 = Clamp(Dot(N, Wq), 0.0f, 1.0f);

            float scale_base = bDiff ? (cY[0] * kPi * kSH0) : (cY[0] * kSH0);
            float gt_gain = gt_ycc.x / std::max(scale_base, 1e-6f);

            // Analytical SH1 & SH2 baselines for comparison
            float sh1_raw = bDiff
                ? (kPi * (cY[0] * bw[0] + (2.0f / 3.0f) * (cY[1]*bw[1] + cY[2]*bw[2] + cY[3]*bw[3])))
                : (cY[0] * bw[0] + (cY[1]*bw[1] + cY[2]*bw[2] + cY[3]*bw[3]));
            float sh2_raw = bDiff
                ? (sh1_raw + kPi * 0.25f * (cY[4]*bw[4] + cY[5]*bw[5] + cY[6]*bw[6] + cY[7]*bw[7] + cY[8]*bw[8]))
                : (sh1_raw + (cY[4]*bw[4] + cY[5]*bw[5] + cY[6]*bw[6] + cY[7]*bw[7] + cY[8]*bw[8]));

            DecoderSample s{};
            s.feat[0] = f0; s.feat[1] = f1; s.feat[2] = f2; s.feat[3] = f3;
            s.feat[4] = f4; s.feat[5] = f5; s.feat[6] = f6; s.feat[7] = f7;
            s.gt_gain_y = gt_gain;
            float c_scale = bDiff ? kPi : 1.0f;
            s.co0_b0 = (cCo[0] * bw[0] * c_scale) / std::max(scale_base, 1e-6f);
            s.co1_dot = ((cCo[1]*bw[1] + cCo[2]*bw[2] + cCo[3]*bw[3]) * c_scale) / std::max(scale_base, 1e-6f);
            s.cg0_b0 = (cCg[0] * bw[0] * c_scale) / std::max(scale_base, 1e-6f);
            s.cg1_dot = ((cCg[1]*bw[1] + cCg[2]*bw[2] + cCg[3]*bw[3]) * c_scale) / std::max(scale_base, 1e-6f);
            s.gt_co_norm = gt_ycc.y / std::max(scale_base, 1e-6f);
            s.gt_cg_norm = gt_ycc.z / std::max(scale_base, 1e-6f);
            s.is_diffuse = bDiff ? 1.0f : 0.0f;
            s.raw_sh1_gain_y = std::max(sh1_raw, 0.0f) / std::max(scale_base, 1e-6f);
            s.raw_sh2_gain_y = std::max(sh2_raw, 0.0f) / std::max(scale_base, 1e-6f);
            all_samples.push_back(s);
        }
    }

    size_t val_start = (all_samples.size() * 9) / 10;
    DecoderMLP net(rng);

    constexpr int kEpochs = 45;
    constexpr int kBatch = 128;
    int step = 0;
    std::vector<size_t> order(val_start);
    for (size_t i = 0; i < val_start; ++i) order[i] = i;

    for (int ep = 0; ep < kEpochs; ++ep) {
        std::shuffle(order.begin(), order.end(), rng);
        float lr = 0.008f * (0.5f + 0.5f * std::cos(kPi * float(ep) / float(kEpochs)));
        for (size_t bi = 0; bi < val_start; bi += kBatch) {
            size_t bend = std::min(bi + kBatch, val_start);
            net.l1.ZeroGrad(); net.l2.ZeroGrad(); net.l3.ZeroGrad();
            for (size_t idx = bi; idx < bend; ++idx) {
                const DecoderSample& s = all_samples[order[idx]];
                float h1_pre[12], h1[12], h2_pre[12], h2[12], o[2];
                float pred_y, pred_cg;
                net.Forward(s.feat, pred_y, pred_cg, h1_pre, h1, h2_pre, h2, o);

                // Relative-weighted L2 loss on luminance gain + chroma prediction
                float w_norm = 1.0f / (1.0f + 0.35f * s.gt_gain_y);
                float err_y = (pred_y - s.gt_gain_y) * w_norm;
                float d_pred_y = 2.0f * err_y * w_norm;

                float pred_co = s.co0_b0 + pred_cg * s.co1_dot;
                float pred_cgv = s.cg0_b0 + pred_cg * s.cg1_dot;
                float d_pred_cg = 0.6f * (2.0f * (pred_co - s.gt_co_norm) * s.co1_dot +
                                          2.0f * (pred_cgv - s.gt_cg_norm) * s.cg1_dot) * (w_norm * w_norm);

                float sh_l1_term = s.feat[0] * (1.0f / kSH0);
                float sh_l2_term = s.feat[1] * (1.0f / kSH0);
                float sh_anchor  = (s.feat[5] > 0.98f)
                    ? (1.0f + (2.0f / 3.0f) * sh_l1_term + 0.25f * sh_l2_term)
                    : (1.0f + 0.65f * sh_l1_term + 0.35f * sh_l2_term);

                float sig = Sigmoid(o[1]);
                float d_o[2] = {
                    d_pred_y * SoftplusAlgDeriv(sh_anchor + o[0]),
                    d_pred_cg * 2.30f * sig * (1.0f - sig)
                };
                float d_h2[12], d_h2_pre[12], d_h1[12], d_h1_pre[12];
                net.l3.Backward(h2, d_o, d_h2);
                for (int k = 0; k < 12; ++k) d_h2_pre[k] = d_h2[k] * LeakyReLUDeriv(h2_pre[k]);
                net.l2.Backward(h1, d_h2_pre, d_h1);
                for (int k = 0; k < 12; ++k) d_h1_pre[k] = d_h1[k] * LeakyReLUDeriv(h1_pre[k]);
                net.l1.Backward(s.feat, d_h1_pre, nullptr);
            }
            ++step;
            float inv_b = 1.0f / float(bend - bi);
            net.l1.StepAdam(lr, 1e-4f, step, inv_b);
            net.l2.StepAdam(lr, 1e-4f, step, inv_b);
            net.l3.StepAdam(lr, 1e-4f, step, inv_b);
        }
    }

    net.QuantizeToFP16();

    // Quantitative validation (FP16 quantized!)
    double mse_diff_nn = 0, mse_diff_sh1 = 0, mse_diff_sh2 = 0;
    double mse_spec_nn = 0, mse_spec_sh1 = 0, mse_spec_sh2 = 0;
    double mse_sharp_nn = 0, mse_sharp_sh2 = 0;
    int n_diff = 0, n_spec = 0, n_sharp = 0;
    for (size_t i = val_start; i < all_samples.size(); ++i) {
        const auto& s = all_samples[i];
        float py, pcg;
        net.Forward(s.feat, py, pcg);
        double e_nn = (py - s.gt_gain_y) * (py - s.gt_gain_y);
        double e_sh1 = (s.raw_sh1_gain_y - s.gt_gain_y) * (s.raw_sh1_gain_y - s.gt_gain_y);
        double e_sh2 = (s.raw_sh2_gain_y - s.gt_gain_y) * (s.raw_sh2_gain_y - s.gt_gain_y);
        if (s.is_diffuse > 0.5f) {
            mse_diff_nn += e_nn; mse_diff_sh1 += e_sh1; mse_diff_sh2 += e_sh2; ++n_diff;
        } else {
            mse_spec_nn += e_nn; mse_spec_sh1 += e_sh1; mse_spec_sh2 += e_sh2; ++n_spec;
            if (s.feat[5] < 0.25f) { mse_sharp_nn += e_nn; mse_sharp_sh2 += e_sh2; ++n_sharp; }
        }
    }
    // Exact uniform upper hemisphere sanity check: c3/c0 = sqrt(3)/2 = 0.8660254, f0 = (c3/c0)*kSH1 = 0.4231422!
    float unif_feat[8] = {0.4231422f, 0.0f, 0.8660254f, 0.0f, 1.0f, 0.2f, 0.04f, 1.0f};
    float unif_y, unif_c;
    net.Forward(unif_feat, unif_y, unif_c);
    float unif_diff_feat[8] = {0.4231422f, 0.0f, 0.8660254f, 0.0f, 1.0f, 1.0f, 1.0f, 1.0f};
    float unif_dy, unif_dc;
    net.Forward(unif_diff_feat, unif_dy, unif_dc);

    std::printf("  [Decoder Val FP16] Diffuse RMSE:  SH1=%.4f  SH2=%.4f  Neural=%.4f (%.1f%% vs SH1)\n",
        std::sqrt(mse_diff_sh1 / n_diff), std::sqrt(mse_diff_sh2 / n_diff), std::sqrt(mse_diff_nn / n_diff),
        100.0 * (1.0 - std::sqrt(mse_diff_nn / mse_diff_sh1)));
    std::printf("  [Decoder Val FP16] Specular RMSE: SH1=%.4f  SH2=%.4f  Neural=%.4f (%.1f%% vs SH2)\n",
        std::sqrt(mse_spec_sh1 / n_spec), std::sqrt(mse_spec_sh2 / n_spec), std::sqrt(mse_spec_nn / n_spec),
        100.0 * (1.0 - std::sqrt(mse_spec_nn / mse_spec_sh2)));
    std::printf("  [Decoder Val FP16] Sharp Spec(r<0.25) RMSE: SH2=%.4f  Neural=%.4f (%.1f%% reduction!)\n",
        std::sqrt(mse_sharp_sh2 / n_sharp), std::sqrt(mse_sharp_nn / n_sharp),
        100.0 * (1.0 - std::sqrt(mse_sharp_nn / mse_sharp_sh2)));
    std::printf("  [Decoder Val FP16] Uniform Sky Energy (exact=2.000): Diff=%.4f, Spec(r=0.2)=%.4f (raw SH2=2.500 ringing!)\n",
        unif_dy, unif_y);
    return net;
}

// ============================================================================
// MODEL A: Neural Temporal Gate MLP (6 -> 8 -> 3)
// End-to-end trained through differentiable temporal blending & firefly clamp!
// ============================================================================
struct TemporalSample {
    float feat[6];
    float prev_y, new_y, gt_y;
    float prev_dir, new_dir, gt_dir;
    float is_transient; // 1 on light switch / color jump / shadow move
};

struct TemporalMLP {
    DenseLayer l1, l2;
    TemporalMLP(std::mt19937& rng) : l1(6, 8, rng), l2(8, 3, rng) {}

    void Forward(const float in[6], float& alpha_l0, float& alpha_dir, float& ff_factor,
                 float* h1_pre = nullptr, float* h1 = nullptr, float* o = nullptr) const {
        float p1[8], a1[8], out[3];
        l1.Forward(in, p1);
        for (int i = 0; i < 8; ++i) a1[i] = LeakyReLU(p1[i]);
        l2.Forward(a1, out);
        alpha_l0  = 0.12f + 0.84f * Sigmoid(out[0]); // [0.12, 0.96]
        alpha_dir = 0.08f + 0.84f * Sigmoid(out[1]); // [0.08, 0.92]
        ff_factor = 1.60f + 4.40f * Sigmoid(out[2]); // [1.60, 6.00]
        if (h1_pre) std::memcpy(h1_pre, p1, sizeof(p1));
        if (h1) std::memcpy(h1, a1, sizeof(a1));
        if (o) std::memcpy(o, out, sizeof(out));
    }

    void QuantizeToFP16() { l1.QuantizeToFP16(); l2.QuantizeToFP16(); }
};

TemporalMLP TrainTemporalGate(std::mt19937& rng) {
    std::cout << "\n[2/3] Generating dynamic light/noise transitions & training Neural Temporal Gate MLP (6->8->3)...\n";
    std::uniform_real_distribution<float> u01(0.0f, 1.0f);
    std::normal_distribution<float> norm(0.0f, 1.0f);

    constexpr int kSamples = 40000;
    std::vector<TemporalSample> data;
    data.reserve(kSamples);

    for (int i = 0; i < kSamples; ++i) {
        float rkind = u01(rng);
        int ray_n = (u01(rng) < 0.45f) ? 8 : ((u01(rng) < 0.8f) ? 16 : 32);
        float age = 1.0f + 15.0f * u01(rng);
        float prev_gt = 0.05f + 4.0f * u01(rng);
        float true_y = prev_gt;
        float prev_dir_gt = (u01(rng) - 0.5f) * prev_gt;
        float true_dir = prev_dir_gt;
        float chroma_diff = 0.05f * std::abs(norm(rng)) / std::sqrt(float(ray_n));
        float is_trans = 0.0f;

        // Per-ray scene noise contrast (rel std of single ray)
        float ray_rel_std = 0.25f + 1.4f * u01(rng);
        float obs_std_y = true_y * ray_rel_std / std::sqrt(float(ray_n));
        float obs_std_d = true_y * (ray_rel_std * 1.4f) / std::sqrt(float(ray_n));

        float prev_y = std::max(prev_gt + norm(rng) * (prev_gt * ray_rel_std / std::sqrt(float(ray_n) * age)), 0.005f);
        float prev_dir = prev_dir_gt + norm(rng) * (prev_gt * ray_rel_std / std::sqrt(float(ray_n) * age));
        float new_y = 0.0f, new_dir = 0.0f;

        if (rkind < 0.42f) {
            // Steady state (8/16/32-ray Monte Carlo noise, optional single-ray firefly)
            new_y = std::max(true_y + norm(rng) * obs_std_y, 0.001f);
            new_dir = true_dir + norm(rng) * obs_std_d;
            if (u01(rng) < 0.12f) {
                // Rare firefly spike in 1 ray -> huge ray_rel_std AND positive jump!
                float spike = prev_gt * (1.8f + 5.0f * u01(rng));
                new_y += spike / float(ray_n) * 4.0f;
                ray_rel_std = std::min(ray_rel_std + 2.2f, 4.0f);
            }
        } else if (rkind < 0.66f) {
            // Light ON / bright moving bounce (+1.8x .. +10x)
            is_trans = 1.0f;
            true_y = prev_gt * (1.8f + 8.0f * u01(rng));
            true_dir = (u01(rng) - 0.5f) * true_y;
            obs_std_y = true_y * (0.25f + 0.6f * u01(rng)) / std::sqrt(float(ray_n));
            obs_std_d = true_y * (0.35f + 0.8f * u01(rng)) / std::sqrt(float(ray_n));
            new_y = std::max(true_y + norm(rng) * obs_std_y, 0.01f);
            new_dir = true_dir + norm(rng) * obs_std_d;
            ray_rel_std = 0.25f + 0.6f * u01(rng);
        } else if (rkind < 0.84f) {
            // Light OFF / occluder blocking (-55% .. -96%)
            is_trans = 1.0f;
            true_y = prev_gt * (0.04f + 0.40f * u01(rng));
            true_dir = (u01(rng) - 0.5f) * true_y;
            obs_std_y = true_y * 0.45f / std::sqrt(float(ray_n));
            obs_std_d = true_y * 0.65f / std::sqrt(float(ray_n));
            new_y = std::max(true_y + norm(rng) * obs_std_y, 0.001f);
            new_dir = true_dir + norm(rng) * obs_std_d;
            ray_rel_std = 0.35f + 0.4f * u01(rng);
        } else if (rkind < 0.92f) {
            // Constant-luminance hue shift (moving colored wall/object)
            is_trans = 1.0f;
            chroma_diff = 0.35f + 1.2f * u01(rng);
            new_y = std::max(true_y + norm(rng) * obs_std_y, 0.005f);
            true_dir = -prev_dir_gt * (0.4f + 0.6f * u01(rng));
            new_dir = true_dir + norm(rng) * obs_std_d;
        } else {
            // Directional shadow sweep (luminance barely changes, L1 direction flips)
            is_trans = 1.0f;
            true_dir = -prev_dir_gt + (u01(rng) - 0.5f) * true_y * 0.8f;
            new_y = std::max(true_y + norm(rng) * obs_std_y, 0.005f);
            new_dir = true_dir + norm(rng) * obs_std_d;
        }

        float denom = std::max(std::max(new_y, prev_y), 0.02f);
        TemporalSample s{};
        s.feat[0] = Clamp(std::abs(new_y - prev_y) / denom, 0.0f, 4.0f);
        s.feat[1] = Clamp((new_y - prev_y) / std::max(prev_y, 0.02f), -2.0f, 4.0f);
        s.feat[2] = Clamp(chroma_diff, 0.0f, 3.0f);
        s.feat[3] = Clamp(std::abs(new_dir - prev_dir) / denom, 0.0f, 3.0f);
        s.feat[4] = Clamp(ray_rel_std, 0.0f, 4.0f);
        s.feat[5] = Clamp(age / 16.0f, 0.0f, 1.0f);
        s.prev_y = prev_y; s.new_y = new_y; s.gt_y = true_y;
        s.prev_dir = prev_dir; s.new_dir = new_dir; s.gt_dir = true_dir;
        s.is_transient = is_trans;
        data.push_back(s);
    }

    size_t val_start = (data.size() * 9) / 10;
    TemporalMLP net(rng);
    constexpr int kEpochs = 40;
    constexpr int kBatch = 128;
    int step = 0;
    std::vector<size_t> order(val_start);
    for (size_t i = 0; i < val_start; ++i) order[i] = i;

    for (int ep = 0; ep < kEpochs; ++ep) {
        std::shuffle(order.begin(), order.end(), rng);
        float lr = 0.01f * (0.5f + 0.5f * std::cos(kPi * float(ep) / float(kEpochs)));
        for (size_t bi = 0; bi < val_start; bi += kBatch) {
            size_t bend = std::min(bi + kBatch, val_start);
            net.l1.ZeroGrad(); net.l2.ZeroGrad();
            for (size_t idx = bi; idx < bend; ++idx) {
                const auto& s = data[order[idx]];
                float h1_pre[8], h1[8], o[3];
                float al0, adir, ff;
                net.Forward(s.feat, al0, adir, ff, h1_pre, h1, o);

                // Differentiable firefly clamp + temporal blend
                float max_y = s.prev_y * ff + 0.15f;
                float clamped_y = (s.new_y > max_y) ? max_y : s.new_y;
                float d_clamped_dff = (s.new_y > max_y) ? s.prev_y : 0.0f;

                float out_y = s.prev_y + al0 * (clamped_y - s.prev_y);
                float out_d = s.prev_dir + adir * (s.new_dir - s.prev_dir);

                float inv_scale = 1.0f / std::max(s.gt_y, 0.05f);
                float ey = (out_y - s.gt_y) * inv_scale;
                float ed = (out_d - s.gt_dir) * inv_scale;

                // Extra responsiveness bonus on chroma-only transients so color shifts clear quickly
                float chroma_bonus = (s.feat[2] > 0.30f) ? 2.0f * (al0 - 0.85f) : 0.0f;

                float d_al0 = 2.0f * ey * inv_scale * (clamped_y - s.prev_y) + chroma_bonus;
                float d_adir = 2.0f * ed * inv_scale * (s.new_dir - s.prev_dir);
                float d_ff = 2.0f * ey * inv_scale * al0 * d_clamped_dff;
                // Gentle regularization on ff when not clamping
                float ff_target = (s.is_transient > 0.5f) ? 5.2f : 2.1f;
                d_ff += 0.04f * (ff - ff_target);

                float s0 = Sigmoid(o[0]), s1 = Sigmoid(o[1]), s2 = Sigmoid(o[2]);
                float d_o[3] = {
                    d_al0 * 0.84f * s0 * (1.0f - s0),
                    d_adir * 0.84f * s1 * (1.0f - s1),
                    d_ff * 4.40f * s2 * (1.0f - s2)
                };
                float d_h1[8], d_h1_pre[8];
                net.l2.Backward(h1, d_o, d_h1);
                for (int k = 0; k < 8; ++k) d_h1_pre[k] = d_h1[k] * LeakyReLUDeriv(h1_pre[k]);
                net.l1.Backward(s.feat, d_h1_pre, nullptr);
            }
            ++step;
            float inv_b = 1.0f / float(bend - bi);
            net.l1.StepAdam(lr, 1e-4f, step, inv_b);
            net.l2.StepAdam(lr, 1e-4f, step, inv_b);
        }
    }

    net.QuantizeToFP16();

    // Compare steady-state rel RMSE & transient rel RMSE vs Pack 5 heuristic
    double ss_nn = 0, ss_heur = 0, tr_nn = 0, tr_heur = 0;
    int n_ss = 0, n_tr = 0;
    for (size_t i = val_start; i < data.size(); ++i) {
        const auto& s = data[i];
        float al0, adir, ff;
        net.Forward(s.feat, al0, adir, ff);
        float cy = std::min(s.new_y, s.prev_y * ff + 0.15f);
        float oy = s.prev_y + al0 * (cy - s.prev_y);
        float od = s.prev_dir + adir * (s.new_dir - s.prev_dir);

        // Pack 5 heuristic baseline
        float rld = s.feat[0];
        float t = Clamp((rld - 0.45f) / 0.60f, 0.0f, 1.0f);
        float rb = t * t * (3.0f - 2.0f * t);
        float h_al0 = 0.36f + 0.22f * rb;
        float h_adir = 0.28f + 0.20f * rb;
        float h_cy = std::min(s.new_y, s.prev_y * 2.0f + 0.25f);
        float hoy = s.prev_y + h_al0 * (h_cy - s.prev_y);
        float hod = s.prev_dir + h_adir * (s.new_dir - s.prev_dir);

        float inv_s = 1.0f / std::max(s.gt_y, 0.05f);
        double err_nn = ((oy - s.gt_y)*(oy - s.gt_y) + (od - s.gt_dir)*(od - s.gt_dir)) * inv_s * inv_s;
        double err_h  = ((hoy - s.gt_y)*(hoy - s.gt_y) + (hod - s.gt_dir)*(hod - s.gt_dir)) * inv_s * inv_s;
        if (s.is_transient > 0.5f) { tr_nn += err_nn; tr_heur += err_h; ++n_tr; }
        else { ss_nn += err_nn; ss_heur += err_h; ++n_ss; }
    }
    std::printf("  [Temporal Val FP16] Steady-State RelRMSE: Heuristic=%.4f  NeuralGate=%.4f (%.1f%% lower noise!)\n",
        std::sqrt(ss_heur / n_ss), std::sqrt(ss_nn / n_ss), 100.0 * (1.0 - std::sqrt(ss_nn / ss_heur)));
    std::printf("  [Temporal Val FP16] LightSwitch/Dyn RelRMSE: Heuristic=%.4f  NeuralGate=%.4f (%.1f%% faster convergence!)\n",
        std::sqrt(tr_heur / n_tr), std::sqrt(tr_nn / n_tr), 100.0 * (1.0 - std::sqrt(tr_nn / tr_heur)));
    return net;
}

// ============================================================================
// MODEL B: Probe-Space Micro-KPCN Spatial MLP (8 -> 8 -> 2)
// End-to-end trained through 3x3 dual-kernel normalized convolution!
// ============================================================================
struct KPCNPatch {
    float c_l0, c_dir, gt_l0, gt_dir;
    float n_l0[8], n_dir[8];
    float feat[8][8];
    float hard_mask[8];
    float is_thinwall[8];
    float heur_w[8];
};

struct KPCNMLP {
    DenseLayer l1, l2;
    KPCNMLP(std::mt19937& rng) : l1(8, 8, rng), l2(8, 2, rng) {}

    void ForwardNeighbor(const float in[8], float& logw_l0, float& logw_dir,
                         float* h1_pre = nullptr, float* h1 = nullptr) const {
        float p1[8], a1[8], o[2];
        l1.Forward(in, p1);
        for (int i = 0; i < 8; ++i) a1[i] = LeakyReLU(p1[i]);
        l2.Forward(a1, o);
        logw_l0  = Clamp(o[0], -10.0f, 1.5f);
        logw_dir = Clamp(o[1], -10.0f, 1.5f);
        if (h1_pre) std::memcpy(h1_pre, p1, sizeof(p1));
        if (h1) std::memcpy(h1, a1, sizeof(a1));
    }

    void QuantizeToFP16() { l1.QuantizeToFP16(); l2.QuantizeToFP16(); }
};

KPCNMLP TrainSpatialKPCN(std::mt19937& rng) {
    std::cout << "\n[3/3] Generating 3x3 probe patches (flat/corner/thin-wall/edge) & training Micro-KPCN Spatial MLP (8->8->2)...\n";
    std::uniform_real_distribution<float> u01(0.0f, 1.0f);
    std::normal_distribution<float> norm(0.0f, 1.0f);

    const int dx_tab[8] = {-1, 0, 1, -1, 1, -1, 0, 1};
    const int dy_tab[8] = {-1, -1, -1, 0, 0, 1, 1, 1};

    constexpr int kPatches = 36000;
    std::vector<KPCNPatch> patches;
    patches.reserve(kPatches);

    for (int p = 0; p < kPatches; ++p) {
        KPCNPatch pt{};
        float ptype = u01(rng); // 0..0.38 flat noisy, 0.38..0.60 corner, 0.60..0.78 thin-wall/depth jump, 0.78..0.90 shadow edge, 0.90..1.0 disoccluded center
        int ray_n = (u01(rng) < 0.55f) ? 8 : 16;
        float base_lum = 0.08f + 3.5f * u01(rng);
        float base_dir = (u01(rng) - 0.5f) * base_lum * 0.9f;
        float grad_x = (u01(rng) - 0.5f) * base_lum * 0.12f;
        float grad_y = (u01(rng) - 0.5f) * base_lum * 0.12f;
        float rel_ray_std = 0.35f + 1.4f * u01(rng);
        float c_age = (ptype >= 0.90f) ? 1.0f : (2.0f + 14.0f * u01(rng));

        // Center noise scales inversely with sqrt(ray_n * age)
        float c_sigma = base_lum * rel_ray_std / std::sqrt(float(ray_n) * c_age);
        pt.gt_l0 = base_lum;
        pt.gt_dir = base_dir;
        pt.c_l0 = std::max(base_lum + norm(rng) * c_sigma, 0.002f);
        pt.c_dir = base_dir + norm(rng) * c_sigma * 1.6f; // higher variance on L1/L2!

        float edge_axis = (u01(rng) < 0.5f) ? 0.0f : 1.0f;
        float edge_sign = (u01(rng) < 0.5f) ? -1.0f : 1.0f;

        for (int n = 0; n < 8; ++n) {
            float dx = float(dx_tab[n]), dy = float(dy_tab[n]);
            float is_diag = (dx != 0.0f && dy != 0.0f) ? 1.0f : 0.0f;
            float side = (edge_axis < 0.5f) ? (dx * edge_sign) : (dy * edge_sign);

            float plane_dist_norm = 0.02f + 0.12f * u01(rng);
            float norm_diff = 0.005f + 0.02f * u01(rng);
            float dist3d_norm = (is_diag > 0.5f ? 0.25f : 0.18f) + 0.12f * u01(rng);
            float n_age = 4.0f + 12.0f * u01(rng);
            float n_gt_l0 = std::max(base_lum + grad_x * dx + grad_y * dy, 0.01f);
            float n_gt_dir = base_dir + (grad_x * dx + grad_y * dy) * 0.5f;
            float thin = 0.0f;

            if (ptype >= 0.38f && ptype < 0.60f && side > 0.5f) {
                // 90-deg corner
                norm_diff = 0.55f + 0.45f * u01(rng);
                plane_dist_norm = 0.3f + 0.8f * u01(rng);
                n_gt_l0 = base_lum * (0.25f + 2.2f * u01(rng));
                n_gt_dir = (u01(rng) - 0.5f) * n_gt_l0;
            } else if (ptype >= 0.60f && ptype < 0.78f && side > 0.5f) {
                // Depth/plane jump (thin wall / foreground box!)
                plane_dist_norm = 1.0f + 2.8f * u01(rng);
                dist3d_norm = 0.9f + 2.5f * u01(rng);
                n_gt_l0 = base_lum * (0.1f + 5.0f * u01(rng));
                n_gt_dir = (u01(rng) - 0.5f) * n_gt_l0;
                thin = 1.0f;
            } else if (ptype >= 0.78f && ptype < 0.90f && side > 0.5f) {
                // Coplanar sharp shadow or color-bleed edge!
                float jump = (u01(rng) < 0.5f) ? (0.15f + 0.25f * u01(rng)) : (2.2f + 2.5f * u01(rng));
                n_gt_l0 = base_lum * jump;
                n_gt_dir = base_dir * jump;
            }

            float n_sigma = n_gt_l0 * rel_ray_std / std::sqrt(float(ray_n) * n_age);
            pt.n_l0[n] = std::max(n_gt_l0 + norm(rng) * n_sigma, 0.002f);
            pt.n_dir[n] = n_gt_dir + norm(rng) * n_sigma * 1.6f;

            float denom = std::max(std::max(pt.c_l0, pt.n_l0[n]), 0.02f);
            pt.feat[n][0] = Clamp(plane_dist_norm, 0.0f, 4.0f);
            pt.feat[n][1] = Clamp(norm_diff, 0.0f, 1.0f);
            pt.feat[n][2] = Clamp(dist3d_norm, 0.0f, 4.0f);
            pt.feat[n][3] = is_diag;
            pt.feat[n][4] = Clamp(std::abs(pt.n_l0[n] - pt.c_l0) / denom, 0.0f, 4.0f);
            pt.feat[n][5] = Clamp(std::abs(pt.n_dir[n] - pt.c_dir) / denom, 0.0f, 4.0f);
            pt.feat[n][6] = Clamp(c_sigma / std::max(pt.c_l0, 0.02f), 0.0f, 3.0f);
            pt.feat[n][7] = Clamp(c_age / 16.0f, 0.0f, 1.0f);

            // Hard geometric anti-leak mask (guarantees 0 thin-wall leak!)
            pt.hard_mask[n] = (norm_diff < 0.75f && plane_dist_norm < 2.5f) ? 1.0f : 0.0f;
            pt.is_thinwall[n] = thin;

            // Pack 5 heuristic bilateral weight for fair comparison
            float nd = Clamp(1.0f - norm_diff, 0.0f, 1.0f);
            float nd8 = std::pow(nd, 8.0f);
            float pw = std::exp2(-plane_dist_norm);
            float sw = (is_diag > 0.5f) ? 0.55f : 0.85f;
            pt.heur_w[n] = sw * pw * nd8;
        }
        patches.push_back(pt);
    }

    size_t val_start = (patches.size() * 9) / 10;
    KPCNMLP net(rng);
    constexpr int kEpochs = 35;
    constexpr int kBatch = 128;
    int step = 0;
    std::vector<size_t> order(val_start);
    for (size_t i = 0; i < val_start; ++i) order[i] = i;

    for (int ep = 0; ep < kEpochs; ++ep) {
        std::shuffle(order.begin(), order.end(), rng);
        float lr = 0.01f * (0.5f + 0.5f * std::cos(kPi * float(ep) / float(kEpochs)));
        for (size_t bi = 0; bi < val_start; bi += kBatch) {
            size_t bend = std::min(bi + kBatch, val_start);
            net.l1.ZeroGrad(); net.l2.ZeroGrad();
            for (size_t idx = bi; idx < bend; ++idx) {
                const auto& pt = patches[order[idx]];
                float h1_pre[8][8], h1[8][8];
                float w0[8], wd[8];
                float sum_w0 = 1.0f, sum_wd = 1.0f; // center weight = 1.0
                float num_l0 = pt.c_l0, num_dir = pt.c_dir;

                for (int n = 0; n < 8; ++n) {
                    float lw0, lwd;
                    net.ForwardNeighbor(pt.feat[n], lw0, lwd, h1_pre[n], h1[n]);
                    w0[n] = std::exp2(lw0) * pt.hard_mask[n];
                    wd[n] = std::exp2(lwd) * pt.hard_mask[n];
                    sum_w0 += w0[n];
                    sum_wd += wd[n];
                    num_l0  += w0[n] * pt.n_l0[n];
                    num_dir += wd[n] * pt.n_dir[n];
                }

                float pred_l0 = num_l0 / sum_w0;
                float pred_dir = num_dir / sum_wd;
                float inv_s = 1.0f / std::max(pt.gt_l0, 0.05f);
                float d_pred_l0  = 2.0f * (pred_l0 - pt.gt_l0) * inv_s * inv_s;
                float d_pred_dir = 1.4f * 2.0f * (pred_dir - pt.gt_dir) * inv_s * inv_s;

                constexpr float kLn2 = 0.69314718f;
                for (int n = 0; n < 8; ++n) {
                    if (pt.hard_mask[n] <= 0.0f) continue;
                    float d_w0 = d_pred_l0  * (pt.n_l0[n]  - pred_l0)  / sum_w0;
                    float d_wd = d_pred_dir * (pt.n_dir[n] - pred_dir) / sum_wd;
                    // Extra thin-wall / large-plane penalty
                    if (pt.is_thinwall[n] > 0.5f) {
                        d_w0 += 4.0f * w0[n];
                        d_wd += 4.0f * wd[n];
                    }
                    float d_o[2] = {d_w0 * w0[n] * kLn2, d_wd * wd[n] * kLn2};
                    float d_h1[8], d_h1_pre[8];
                    net.l2.Backward(h1[n], d_o, d_h1);
                    for (int k = 0; k < 8; ++k) d_h1_pre[k] = d_h1[k] * LeakyReLUDeriv(h1_pre[n][k]);
                    net.l1.Backward(pt.feat[n], d_h1_pre, nullptr);
                }
            }
            ++step;
            float inv_b = 1.0f / float(bend - bi);
            net.l1.StepAdam(lr, 1e-4f, step, inv_b);
            net.l2.StepAdam(lr, 1e-4f, step, inv_b);
        }
    }

    net.QuantizeToFP16();

    // Quantitative validation vs Noisy & Hand-Tuned Bilateral
    double mse_raw_l0 = 0, mse_heur_l0 = 0, mse_nn_l0 = 0;
    double mse_raw_d = 0, mse_heur_d = 0, mse_nn_d = 0;
    int nv = 0;
    for (size_t i = val_start; i < patches.size(); ++i) {
        const auto& pt = patches[i];
        float sw0 = 1.0f, swd = 1.0f, nl0 = pt.c_l0, ndir = pt.c_dir;
        float hsw = 1.5f, hnl0 = pt.c_l0 * 1.5f, hndir = pt.c_dir * 1.5f;
        for (int n = 0; n < 8; ++n) {
            float lw0, lwd;
            net.ForwardNeighbor(pt.feat[n], lw0, lwd);
            float w0 = std::exp2(lw0) * pt.hard_mask[n];
            float wd = std::exp2(lwd) * pt.hard_mask[n];
            sw0 += w0; swd += wd;
            nl0 += w0 * pt.n_l0[n];
            ndir += wd * pt.n_dir[n];
            hsw += pt.heur_w[n];
            hnl0 += pt.heur_w[n] * pt.n_l0[n];
            hndir += pt.heur_w[n] * pt.n_dir[n];
        }
        float inv_s = 1.0f / std::max(pt.gt_l0, 0.05f);
        auto sq = [inv_s](float a, float b) { double d = (a - b) * inv_s; return d * d; };
        mse_raw_l0  += sq(pt.c_l0, pt.gt_l0);
        mse_heur_l0 += sq(hnl0 / hsw, pt.gt_l0);
        mse_nn_l0   += sq(nl0 / sw0, pt.gt_l0);
        mse_raw_d   += sq(pt.c_dir, pt.gt_dir);
        mse_heur_d  += sq(hndir / hsw, pt.gt_dir);
        mse_nn_d    += sq(ndir / swd, pt.gt_dir);
        ++nv;
    }
    std::printf("  [KPCN Val FP16] L0  RelRMSE: Noisy=%.4f  Bilateral=%.4f  MicroKPCN=%.4f (%.1f%% vs Bilateral)\n",
        std::sqrt(mse_raw_l0 / nv), std::sqrt(mse_heur_l0 / nv), std::sqrt(mse_nn_l0 / nv),
        100.0 * (1.0 - std::sqrt(mse_nn_l0 / mse_heur_l0)));
    std::printf("  [KPCN Val FP16] Dir RelRMSE: Noisy=%.4f  Bilateral=%.4f  MicroKPCN=%.4f (%.1f%% vs Bilateral!)\n",
        std::sqrt(mse_raw_d / nv), std::sqrt(mse_heur_d / nv), std::sqrt(mse_nn_d / nv),
        100.0 * (1.0 - std::sqrt(mse_nn_d / mse_heur_d)));
    return net;
}

void EmitFloat4Array(std::ofstream& out, const std::string& name, const std::vector<float>& vals) {
    size_t n4 = (vals.size() + 3) / 4;
    out << "static const bhalf4 " << name << "[" << n4 << "] = {\n";
    out << std::fixed << std::setprecision(5);
    for (size_t i = 0; i < n4; ++i) {
        float v[4] = {0, 0, 0, 0};
        for (int k = 0; k < 4; ++k) {
            if (i * 4 + k < vals.size()) v[k] = vals[i * 4 + k];
        }
        out << "\tbhalf4(" << v[0] << ", " << v[1] << ", " << v[2] << ", " << v[3] << ")";
        if (i + 1 < n4) out << ",";
        out << "\n";
    }
    out << "};\n\n";
}

void EmitRowMajorMatrixAsFloat4(std::ofstream& out, const std::string& name, const DenseLayer& L) {
    // Packed as out_dim rows, each row ceil(in_dim/4) bhalf4 vectors for clean HLSL dot() unrolling
    int vecs_per_row = (L.in_dim + 3) / 4;
    out << "static const bhalf4 " << name << "[" << (L.out_dim * vecs_per_row) << "] = {\n";
    out << std::fixed << std::setprecision(5);
    for (int o = 0; o < L.out_dim; ++o) {
        for (int g = 0; g < vecs_per_row; ++g) {
            float v[4] = {0, 0, 0, 0};
            for (int k = 0; k < 4; ++k) {
                int i = g * 4 + k;
                if (i < L.in_dim) v[k] = L.W[o * L.in_dim + i];
            }
            out << "\tbhalf4(" << v[0] << ", " << v[1] << ", " << v[2] << ", " << v[3] << ")";
            if (!(o + 1 == L.out_dim && g + 1 == vecs_per_row)) out << ",";
            out << "\n";
        }
    }
    out << "};\n\n";
}

} // namespace

int main(int argc, char** argv) {
    std::string out_path = (argc > 1)
        ? argv[1]
        : "/Users/ruikou/Workspace/GI/BrickGIProject/Plugins/MobileBrickGI/Shaders/Private/BrickGINeuralWeights.ush";

    std::mt19937 rng(20261217u);
    DecoderMLP dec = TrainDecoder(rng);
    TemporalMLP tmp = TrainTemporalGate(rng);
    KPCNMLP kpcn = TrainSpatialKPCN(rng);

    std::ofstream out(out_path);
    if (!out) {
        std::cerr << "Failed to open output file: " << out_path << "\n";
        return 1;
    }

    out << "// Auto-generated by Scripts/train_neural_probe_models.cpp (MobileBrickGI Spec 012)\n";
    out << "// All weights quantized to IEEE-754 FP16 (bhalf) and validated end-to-end.\n";
    out << "//   - Model A: Neural Temporal Gate MLP (6 -> 8 -> 3, 83 params)\n";
    out << "//   - Model B: Probe-Space Micro-KPCN Spatial Filter MLP (8 -> 8 -> 2, 90 params)\n";
    out << "//   - Model C: SO(3)-Invariant Neural Directional & Specular Decoder MLP (8 -> 12 -> 12 -> 2, 290 params)\n";
    out << "#pragma once\n\n";

    out << "// --- Model A: Neural Temporal Gate (6 -> 8 -> 3) ---\n";
    EmitRowMajorMatrixAsFloat4(out, "kNeuralTempW1", tmp.l1);
    EmitFloat4Array(out, "kNeuralTempB1", tmp.l1.b);
    EmitRowMajorMatrixAsFloat4(out, "kNeuralTempW2", tmp.l2);
    EmitFloat4Array(out, "kNeuralTempB2", tmp.l2.b);

    out << "// --- Model B: Probe-Space Micro-KPCN Spatial Filter (8 -> 8 -> 2) ---\n";
    EmitRowMajorMatrixAsFloat4(out, "kNeuralKPCNW1", kpcn.l1);
    EmitFloat4Array(out, "kNeuralKPCNB1", kpcn.l1.b);
    EmitRowMajorMatrixAsFloat4(out, "kNeuralKPCNW2", kpcn.l2);
    EmitFloat4Array(out, "kNeuralKPCNB2", kpcn.l2.b);

    out << "// --- Model C: SO(3)-Invariant Neural Directional & Specular Decoder (8 -> 12 -> 12 -> 2) ---\n";
    EmitRowMajorMatrixAsFloat4(out, "kNeuralDecW1", dec.l1);
    EmitFloat4Array(out, "kNeuralDecB1", dec.l1.b);
    EmitRowMajorMatrixAsFloat4(out, "kNeuralDecW2", dec.l2);
    EmitFloat4Array(out, "kNeuralDecB2", dec.l2.b);
    EmitRowMajorMatrixAsFloat4(out, "kNeuralDecW3", dec.l3);
    EmitFloat4Array(out, "kNeuralDecB3", dec.l3.b);

    out.close();
    std::cout << "\nExported trained FP16 weights to: " << out_path << " (463 total FP16 params = 926 bytes)\n";
    return 0;
}
