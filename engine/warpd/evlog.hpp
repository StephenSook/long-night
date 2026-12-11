// evlog.hpp: the longnight-evidence/1 event log that warpd appends to.
//
// One JSON object per line: the header (copied verbatim from the file the
// runner prepares), ordered events, then one result footer. Events are written
// in the canonical form the verifier hashes (sorted keys, no spaces, ASCII), so
// the normalized hash warpd prints is the same one tools/verify_evidence.py
// recomputes. See docs/EVIDENCE-FORMAT.md.
#pragma once

#include <algorithm>
#include <cerrno>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include <fcntl.h>
#include <unistd.h>

#include "sha256.hpp"

namespace evlog {

// JSON string escape matching Python json.dumps(ensure_ascii=True) for the
// bytes we emit: quote, backslash and the five short escapes; every other byte
// outside printable ASCII becomes \u00XX (read back as that code point).
inline void escape_into(std::string &out, std::string_view s)
{
    static const char hex[] = "0123456789abcdef";
    out.push_back('"');
    for (unsigned char c : s) {
        switch (c) {
        case '"': out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        case '\b': out += "\\b"; break;
        case '\f': out += "\\f"; break;
        default:
            if (c < 0x20 || c > 0x7e) {
                out += "\\u00";
                out.push_back(hex[c >> 4]);
                out.push_back(hex[c & 0xf]);
            } else {
                out.push_back(static_cast<char>(c));
            }
        }
    }
    out.push_back('"');
}

// Parse a flat JSON object whose values are integers, true, false, null or
// plain strings, and re-emit it in canonical form. Returns false on anything
// else (nested values, floats, duplicate keys, trailing text).
inline bool canon_flat_object(std::string_view in, std::string &out)
{
    std::size_t i = 0;
    auto ws = [&] {
        while (i < in.size() && (in[i] == ' ' || in[i] == '\t' || in[i] == '\r' || in[i] == '\n')) i++;
    };
    auto parse_string = [&](std::string &s) -> bool {
        if (i >= in.size() || in[i] != '"') return false;
        i++;
        while (i < in.size()) {
            char c = in[i++];
            if (c == '"') return true;
            if (static_cast<unsigned char>(c) < 0x20) return false;
            if (c != '\\') {
                s.push_back(c);
                continue;
            }
            if (i >= in.size()) return false;
            char e = in[i++];
            switch (e) {
            case '"': s.push_back('"'); break;
            case '\\': s.push_back('\\'); break;
            case '/': s.push_back('/'); break;
            case 'n': s.push_back('\n'); break;
            case 'r': s.push_back('\r'); break;
            case 't': s.push_back('\t'); break;
            case 'b': s.push_back('\b'); break;
            case 'f': s.push_back('\f'); break;
            case 'u': {
                if (i + 4 > in.size()) return false;
                char tmp[5] = {in[i], in[i + 1], in[i + 2], in[i + 3], 0};
                char *end = nullptr;
                long v = std::strtol(tmp, &end, 16);
                if (end != tmp + 4 || v > 0xff) return false;
                s.push_back(static_cast<char>(v));
                i += 4;
                break;
            }
            default: return false;
            }
        }
        return false;
    };
    std::vector<std::pair<std::string, std::string>> fields;
    ws();
    if (i >= in.size() || in[i] != '{') return false;
    i++;
    ws();
    if (i < in.size() && in[i] == '}') {
        i++;
    } else {
        for (;;) {
            ws();
            std::string key;
            if (!parse_string(key)) return false;
            ws();
            if (i >= in.size() || in[i] != ':') return false;
            i++;
            ws();
            std::string value;
            if (i < in.size() && in[i] == '"') {
                std::string raw;
                if (!parse_string(raw)) return false;
                escape_into(value, raw);
            } else if (in.substr(i, 4) == "true") {
                value = "true";
                i += 4;
            } else if (in.substr(i, 5) == "false") {
                value = "false";
                i += 5;
            } else if (in.substr(i, 4) == "null") {
                value = "null";
                i += 4;
            } else {
                std::size_t start = i;
                if (i < in.size() && in[i] == '-') i++;
                std::size_t digits = i;
                while (i < in.size() && in[i] >= '0' && in[i] <= '9') i++;
                if (i == digits || (in[digits] == '0' && i - digits > 1)) return false;
                if (i < in.size() && (in[i] == '.' || in[i] == 'e' || in[i] == 'E')) return false;
                std::string num(in.substr(start, i - start));
                errno = 0;
                long long v = std::strtoll(num.c_str(), nullptr, 10);
                if (errno == ERANGE) return false;
                char buf[32];
                std::snprintf(buf, sizeof buf, "%lld", v);
                value = buf;
            }
            for (auto &f : fields)
                if (f.first == key) return false;
            fields.emplace_back(std::move(key), std::move(value));
            ws();
            if (i < in.size() && in[i] == ',') {
                i++;
                continue;
            }
            if (i < in.size() && in[i] == '}') {
                i++;
                break;
            }
            return false;
        }
    }
    ws();
    if (i != in.size()) return false;
    // Python sorts keys by code point; std::string compares bytes, which agrees for ASCII.
    std::sort(fields.begin(), fields.end(), [](auto &a, auto &b) { return a.first < b.first; });
    out.push_back('{');
    for (std::size_t k = 0; k < fields.size(); k++) {
        if (k) out.push_back(',');
        escape_into(out, fields[k].first);
        out.push_back(':');
        out += fields[k].second;
    }
    out.push_back('}');
    return true;
}

inline bool valid_kind(std::string_view k)
{
    if (k.empty() || k.size() > 32) return false;
    return std::all_of(k.begin(), k.end(), [](char c) { return (c >= 'a' && c <= 'z') || c == '_' || (c >= '0' && c <= '9'); });
}

// Kinds only warpd may write, plus record type names and the raw-text
// wrapper. A member line that names one of these is logged as raw text, so a
// program under test cannot void a run, fake an escape or forge a record.
inline bool reserved_kind(std::string_view k)
{
    return k == "void" || k == "uncovered" || k == "out" || k == "result" || k == "header" || k == "event";
}

// Member slot that marks warpd's own events (void, uncovered). Members never
// get this slot; tools/verify_evidence.py rejects a reserved kind on any other.
constexpr std::uint32_t kWarpdMember = 0xFFFFFFFFu;

class Log {
public:
    ~Log() { close_file(); }

    // Opens a new file (never an existing one) and writes the header line.
    bool open(const char *path, const std::string &header_line)
    {
        int fd = ::open(path, O_WRONLY | O_CREAT | O_EXCL | O_APPEND | O_CLOEXEC, 0644);
        if (fd < 0) return false;
        fd_ = ::fdopen(fd, "a");
        if (!fd_) {
            ::close(fd);
            return false;
        }
        std::setvbuf(fd_, nullptr, _IOFBF, 1 << 16);
        std::fputs(header_line.c_str(), fd_);
        std::fputc('\n', fd_);
        std::fflush(fd_);
        return !std::ferror(fd_);
    }

    bool is_open() const { return fd_ != nullptr; }
    std::uint64_t events() const { return count_; }
    bool failed() const { return first_fail_.has_value(); }
    bool voided() const { return void_; }

    // A line from a member. The kind must already be checked: valid_kind and
    // not reserved_kind (warpd turns anything else into an `out` event). The
    // first `fail` sets the failure time; nothing a member writes can void a run.
    void member_event(std::uint64_t vns, std::uint32_t member, std::uint32_t tid, std::string_view kind,
                      const std::string &detail_canon)
    {
        if (reserved_kind(kind) && kind != "out") return; // refused: never written under a member slot
        write(vns, member, tid, kind, detail_canon);
        if (kind == "fail" && !first_fail_) {
            first_fail_ = vns;
            if (fd_) std::fflush(fd_);
        }
    }

    // warpd's own observation (for example `uncovered`), under kWarpdMember.
    void warpd_event(std::uint64_t vns, std::string_view kind, const std::string &detail_canon)
    {
        write(vns, kWarpdMember, 0, kind, detail_canon);
    }

    // Marks the run VOID. Only warpd's own code calls this.
    void void_run(std::uint64_t vns, const std::string &detail_canon)
    {
        if (!fd_ || finished_) return;
        write(vns, kWarpdMember, 0, "void", detail_canon);
        void_ = true;
        std::fflush(fd_);
    }

    // Writes the footer. Outcome: VOID if a void event was written, else
    // FAIL_DETECTED if a fail event was written, else NO_FAILURE.
    bool finish(const char **outcome_out = nullptr)
    {
        if (!fd_ || finished_) return false;
        finished_ = true;
        const char *outcome = void_ ? "VOID" : first_fail_ ? "FAIL_DETECTED" : "NO_FAILURE";
        if (outcome_out) *outcome_out = outcome;
        std::string digest = hash_.hex();
        char fail[32] = "null";
        if (!void_ && first_fail_) std::snprintf(fail, sizeof fail, "%" PRIu64, *first_fail_);
        std::fprintf(fd_,
                     "{\"events\":%" PRIu64 ",\"failure_vns\":%s,\"normalized_sha256\":\"%s\",\"outcome\":\"%s\",\"type\":\"result\"}\n",
                     count_, fail, digest.c_str(), outcome);
        bool ok = std::fflush(fd_) == 0 && !std::ferror(fd_);
        digest_ = digest;
        return ok;
    }

    const std::string &digest() const { return digest_; }
    void flush() { if (fd_) std::fflush(fd_); }

    void close_file()
    {
        if (fd_) std::fclose(fd_);
        fd_ = nullptr;
    }

private:
    // detail_canon must already be canonical (canon_flat_object or built by escape_into).
    void write(std::uint64_t vns, std::uint32_t member, std::uint32_t tid, std::string_view kind,
               const std::string &detail_canon)
    {
        if (!fd_ || finished_) return;
        line_.clear();
        line_ += "{\"detail\":";
        line_ += detail_canon;
        line_ += ",\"kind\":";
        escape_into(line_, kind);
        char nums[160];
        std::snprintf(nums, sizeof nums,
                      ",\"member\":%" PRIu32 ",\"seq\":%" PRIu64 ",\"tid\":%" PRIu32 ",\"type\":\"event\",\"vns\":%" PRIu64 "}",
                      member, count_, tid, vns);
        line_ += nums;
        if (count_) hash_.update("\n", 1);
        hash_.update(line_);
        line_.push_back('\n');
        std::fwrite(line_.data(), 1, line_.size(), fd_);
        count_++;
    }

    std::FILE *fd_ = nullptr;
    Sha256 hash_;
    std::uint64_t count_ = 0;
    std::optional<std::uint64_t> first_fail_;
    bool void_ = false;
    bool finished_ = false;
    std::string line_;
    std::string digest_;
};

} // namespace evlog
