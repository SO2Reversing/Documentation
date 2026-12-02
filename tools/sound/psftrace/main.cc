// Minimal PSF1 -> WAV renderer around Audacious' Audio Overload based PSF engine (HLE BIOS).
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include "ao.h"
#include "psx.h"
#include "peops/spu.h"
bool stop_flag = false;
extern FILE *g_trace; extern long g_trace_frames; void trace_add_watch(uint32_t);
static std::string g_dir;
static FILE *g_out; static long g_frames = 0, g_max = 0;
Index<char> ao_get_lib(char *filename) {
    Index<char> r; std::string p = g_dir + "/" + filename;
    FILE *f = fopen(p.c_str(), "rb"); if (!f) { fprintf(stderr, "lib not found %s\n", p.c_str()); return r; }
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    r.resize(n); if (fread(r.begin(), 1, n, f) != (size_t)n) {} fclose(f); return r;
}
static void update(const void *buf, int bytes) {
    if (stop_flag) return;
    fwrite(buf, 1, bytes, g_out); g_frames += bytes / 4; g_trace_frames = g_frames;
}
int main(int argc, char **argv) {
    if (argc < 4) { fprintf(stderr, "usage: psfrender in.psf out.raw seconds\n"); return 1; }
    std::string in = argv[1]; size_t sl = in.rfind('/'); g_dir = sl == std::string::npos ? "." : in.substr(0, sl);
    FILE *f = fopen(argv[1], "rb"); fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    std::vector<uint8_t> b(n); if (fread(b.data(), 1, n, f) != (size_t)n) {} fclose(f);
    g_out = fopen(argv[2], "wb"); g_max = (long)(atof(argv[3]) * 44100);
    if (argc > 4) { g_trace = fopen(argv[4], "w"); for (int i = 5; i < argc; i++) trace_add_watch((uint32_t)strtoul(argv[i], nullptr, 16)); }
    if (psf_start(b.data(), (uint32_t)n) != AO_SUCCESS) { fprintf(stderr, "psf_start failed\n"); return 2; }
    // Same loop as psf_execute, but bounded by the number of SPU steps (one output frame each),
    // so tracks that fall silent still end on time.
    long steps = 0;
    while (steps < g_max) {
        for (int i = 0; i < 44100 / 60 && steps < g_max; i++, steps++) { psx_hw_slice(); SPUasync(384, update); }
        psx_hw_frame();
    }
    // pad to the requested length if the SPU produced fewer frames
    static const char zero[4] = {0, 0, 0, 0};
    while (g_frames < g_max) { fwrite(zero, 1, 4, g_out); g_frames++; }
    psf_stop(); fclose(g_out); if (g_trace) fclose(g_trace);
    fprintf(stderr, "%ld frames\n", g_frames); return 0;
}
