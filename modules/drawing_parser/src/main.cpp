#include <poppler-document.h>
#include <poppler-page.h>
#include <poppler-global.h>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <memory>
#include <random>
#include <regex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <system_error>
#include <utility>
#include <vector>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <cerrno>
#include <fcntl.h>
#include <unistd.h>
#endif

namespace fs = std::filesystem;
constexpr std::uintmax_t MAX_INPUT_BYTES = 100ULL * 1024 * 1024;
constexpr size_t MAX_PAGE_TEXT_BYTES = 2ULL * 1024 * 1024;
constexpr size_t MAX_TOTAL_TEXT_BYTES = 20ULL * 1024 * 1024;
constexpr size_t MAX_WORDS_PER_PAGE = 100000;
constexpr size_t MAX_LINES_TOTAL = 100000;
constexpr size_t MAX_LINE_BYTES = 16 * 1024;
constexpr size_t MAX_QUERY_COUNT = 32;
constexpr size_t MAX_QUERY_BYTES = 512;
constexpr size_t MAX_RESULT_ITEMS = 10000;
constexpr size_t MAX_RESULT_CONTEXT_BYTES = 1ULL * 1024 * 1024;
constexpr size_t MAX_JSON_BYTES = 32ULL * 1024 * 1024;
constexpr int MAX_PAGES = 5000;
struct Box {
    double x0{}, y0{}, x1{}, y1{};
};
static bool valid_box(const Box& box) {
    return std::isfinite(box.x0) && std::isfinite(box.y0) && std::isfinite(box.x1) &&
           std::isfinite(box.y1) && box.x1 > box.x0 && box.y1 > box.y0;
}
struct Word {
    std::string text;
    Box box;
    bool space_after{};
};
struct Line {
    std::string text;
    Box box;
    int page{};
};
struct Hit {
    std::string query, text;
    int page{};
    Box box;
    double page_x{}, page_y{}, page_w{1}, page_h{1};
    bool exact_line{};
};
struct Variant {
    std::string name;
    int page{};
    Box box;
    std::string context;
};
struct Dimension {
    std::string value, context;
    int page{};
    Box box;
};
struct Note {
    std::string category, text;
    int page{};
    Box box;
};

static std::string from_utf8(const poppler::ustring& value) {
    const auto bytes = value.to_utf8();
    return std::string(bytes.begin(), bytes.end());
}
static std::string wide_utf8(const wchar_t* value) {
#ifdef _WIN32
    int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value, -1, nullptr, 0, nullptr, nullptr);
    if (n <= 0) throw std::runtime_error("Invalid UTF-16 command-line argument.");
    std::string out(static_cast<size_t>(n), '\0');
    if (WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value, -1, out.data(), n, nullptr, nullptr) != n)
        throw std::runtime_error("Could not convert a command-line argument to UTF-8.");
    out.pop_back();
    return out;
#else
    (void)value;
    return {};
#endif
}
static std::string path_utf8(const fs::path& path) {
#ifdef _WIN32
    return wide_utf8(path.wstring().c_str());
#else
    return path.string();
#endif
}
static void append_utf8(std::string& out, std::uint32_t cp) {
    if (cp <= 0x7f) out.push_back(static_cast<char>(cp));
    else if (cp <= 0x7ff) {
        out.push_back(static_cast<char>(0xc0 | (cp >> 6)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3f)));
    } else if (cp <= 0xffff) {
        out.push_back(static_cast<char>(0xe0 | (cp >> 12)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3f)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3f)));
    } else {
        out.push_back(static_cast<char>(0xf0 | (cp >> 18)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3f)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3f)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3f)));
    }
}
static bool is_valid_utf8(const std::string& text) {
    for (size_t i = 0; i < text.size();) {
        const unsigned char first = static_cast<unsigned char>(text[i]);
        if (first <= 0x7f) {
            ++i;
            continue;
        }
        size_t length = 0;
        std::uint32_t cp = 0;
        if (first >= 0xc2 && first <= 0xdf) {
            length = 2;
            cp = first & 0x1f;
        } else if (first >= 0xe0 && first <= 0xef) {
            length = 3;
            cp = first & 0x0f;
        } else if (first >= 0xf0 && first <= 0xf4) {
            length = 4;
            cp = first & 0x07;
        } else {
            return false;
        }
        if (i + length > text.size()) return false;
        for (size_t offset = 1; offset < length; ++offset) {
            const unsigned char next = static_cast<unsigned char>(text[i + offset]);
            if ((next & 0xc0) != 0x80) return false;
            cp = (cp << 6) | (next & 0x3f);
        }
        if ((length == 3 && cp < 0x800) || (length == 4 && cp < 0x10000) ||
            (cp >= 0xd800 && cp <= 0xdfff) || cp > 0x10ffff)
            return false;
        i += length;
    }
    return true;
}
static std::string normalize(const std::string& value) {
    std::string out;
    out.reserve(value.size());
    bool pending_space = false;
    for (size_t i = 0; i < value.size();) {
        const unsigned char first = static_cast<unsigned char>(value[i]);
        std::uint32_t cp = first;
        size_t length = 1;
        if ((first & 0xe0) == 0xc0 && i + 1 < value.size()) {
            cp = ((first & 0x1f) << 6) | (static_cast<unsigned char>(value[i + 1]) & 0x3f);
            length = 2;
        } else if ((first & 0xf0) == 0xe0 && i + 2 < value.size()) {
            cp = ((first & 0x0f) << 12) | ((static_cast<unsigned char>(value[i + 1]) & 0x3f) << 6) |
                 (static_cast<unsigned char>(value[i + 2]) & 0x3f);
            length = 3;
        } else if ((first & 0xf8) == 0xf0 && i + 3 < value.size()) {
            cp = ((first & 0x07) << 18) | ((static_cast<unsigned char>(value[i + 1]) & 0x3f) << 12) |
                 ((static_cast<unsigned char>(value[i + 2]) & 0x3f) << 6) |
                 (static_cast<unsigned char>(value[i + 3]) & 0x3f);
            length = 4;
        }
        i += length;
        const bool unicode_space = cp == 0x00a0 || (cp >= 0x2000 && cp <= 0x200a) || cp == 0x2028 ||
                                   cp == 0x2029 || cp == 0x202f || cp == 0x205f || cp == 0x3000;
        const bool dash = cp == '-' || (cp >= 0x2010 && cp <= 0x2015) || cp == 0x2212;
        if ((cp < 0x80 && std::isspace(static_cast<unsigned char>(cp))) || unicode_space) {
            pending_space = !out.empty();
            continue;
        }
        if (dash) {
            if (!out.empty() && out.back() == ' ') out.pop_back();
            out.push_back('-');
            pending_space = false;
            continue;
        }
        if (pending_space && !out.empty() && out.back() != '-') out.push_back(' ');
        pending_space = false;
        if (cp >= 'A' && cp <= 'Z') cp += 'a' - 'A';
        else if (cp == 0x0401) cp = 0x0451;
        else if (cp >= 0x0410 && cp <= 0x042f) cp += 0x20;
        append_utf8(out, cp);
    }
    return out;
}
static std::string json_escape(const std::string& s) {
    std::string out;
    for (size_t i = 0; i < s.size(); ++i) {
        const unsigned char c = static_cast<unsigned char>(s[i]);
        if (i + 2 < s.size() && c == 0xe2 && static_cast<unsigned char>(s[i + 1]) == 0x80) {
            const unsigned char mark = static_cast<unsigned char>(s[i + 2]);
            const char* escaped = nullptr;
            switch (mark) {
                case 0xa8: escaped = "\\u2028"; break;
                case 0xa9: escaped = "\\u2029"; break;
                case 0xaa: escaped = "\\u202a"; break;
                case 0xab: escaped = "\\u202b"; break;
                case 0xac: escaped = "\\u202c"; break;
                case 0xad: escaped = "\\u202d"; break;
                case 0xae: escaped = "\\u202e"; break;
                default: break;
            }
            if (escaped) {
                out += escaped;
                i += 2;
                continue;
            }
        }
        if (i + 2 < s.size() && c == 0xe2 && static_cast<unsigned char>(s[i + 1]) == 0x81) {
            const unsigned char mark = static_cast<unsigned char>(s[i + 2]);
            if (mark >= 0xa6 && mark <= 0xa9) {
                out += "\\u206";
                out.push_back(static_cast<char>('0' + (mark - 0xa0)));
                i += 2;
                continue;
            }
        }
        switch (c) {
            case '"':
                out += "\\\"";
                break;
            case '\\':
                out += "\\\\";
                break;
            case '\n':
                out += "\\n";
                break;
            case '\r':
                out += "\\r";
                break;
            case '\t':
                out += "\\t";
                break;
            default:
                if (c < 0x20) {
                    const char h[] = "0123456789abcdef";
                    out += "\\u00";
                    out += h[c >> 4];
                    out += h[c & 15];
                } else
                    out += static_cast<char>(c);
        }
    }
    return out;
}
static std::vector<Line> extract_lines(poppler::page& page, int page_no) {
    std::vector<Word> words;
    size_t page_text_bytes = 0;
    const auto page_rect = page.page_rect();
    const Box page_box{page_rect.left(), page_rect.top(), page_rect.right(), page_rect.bottom()};
    if (!valid_box(page_box)) throw std::runtime_error("PDF page has invalid dimensions.");
    for (auto& item : page.text_list()) {
        std::string text = from_utf8(item.text());
        if (text.empty()) continue;
        if (text.size() > MAX_LINE_BYTES)
            throw std::runtime_error("A PDF text fragment exceeds the 16 KiB safety limit.");
        auto r = item.bbox();
        Box box{r.left(), r.top(), r.right(), r.bottom()};
        if (!valid_box(box)) continue;
        box.x0 = std::clamp(box.x0, page_box.x0, page_box.x1);
        box.y0 = std::clamp(box.y0, page_box.y0, page_box.y1);
        box.x1 = std::clamp(box.x1, page_box.x0, page_box.x1);
        box.y1 = std::clamp(box.y1, page_box.y0, page_box.y1);
        if (!valid_box(box)) continue;
        if (words.size() >= MAX_WORDS_PER_PAGE)
            throw std::runtime_error("A PDF page contains too many text fragments.");
        page_text_bytes += text.size();
        if (page_text_bytes > MAX_PAGE_TEXT_BYTES)
            throw std::runtime_error("A PDF page contains too much extractable text.");
        words.push_back({std::move(text), box, item.has_space_after()});
    }
    std::sort(words.begin(), words.end(), [](const Word& a, const Word& b) {
        const double ay = (a.box.y0 + a.box.y1) / 2, by = (b.box.y0 + b.box.y1) / 2;
        if (ay != by) return ay < by;
        return a.box.x0 < b.box.x0;
    });
    std::vector<std::vector<Word>> rows;
    std::vector<double> row_y_sums;
    for (const auto& word : words) {
        const double cy = (word.box.y0 + word.box.y1) / 2;
        const double height = word.box.y1 - word.box.y0;
        const bool same_row = !rows.empty() &&
            std::abs(cy - row_y_sums.back() / rows.back().size()) <= std::max(2.0, height * 0.35);
        if (!same_row) {
            rows.push_back({word});
            row_y_sums.push_back(cy);
        } else {
            rows.back().push_back(word);
            row_y_sums.back() += cy;
        }
    }
    std::vector<Line> lines;
    for (auto& row : rows) {
        std::sort(row.begin(), row.end(), [](const Word& a, const Word& b) { return a.box.x0 < b.box.x0; });
        Line line;
        line.page = page_no;
        bool has_word = false;
        for (size_t i = 0; i < row.size(); ++i) {
            const double gap = i ? row[i].box.x0 - row[i - 1].box.x1 : 0.0;
            const double height = row[i].box.y1 - row[i].box.y0;
            const bool separated_label = i && gap > std::max(18.0, height * 2.0);
            if (separated_label && has_word) {
                lines.push_back(std::move(line));
                line = Line{};
                line.page = page_no;
                has_word = false;
            }
            const bool insert_space = has_word && (row[i - 1].space_after || gap > 1.5);
            const size_t added_bytes = row[i].text.size() + static_cast<size_t>(insert_space);
            if (line.text.size() > MAX_LINE_BYTES || added_bytes > MAX_LINE_BYTES - line.text.size())
                throw std::runtime_error("A reconstructed PDF text line exceeds the 16 KiB safety limit.");
            if (!has_word) {
                line.box = row[i].box;
                has_word = true;
            } else {
                if (insert_space)
                    line.text.push_back(' ');
                line.box.x0 = std::min(line.box.x0, row[i].box.x0);
                line.box.y0 = std::min(line.box.y0, row[i].box.y0);
                line.box.x1 = std::max(line.box.x1, row[i].box.x1);
                line.box.y1 = std::max(line.box.y1, row[i].box.y1);
            }
            line.text += row[i].text;
        }
        if (has_word) lines.push_back(std::move(line));
    }
    return lines;
}
static std::vector<Hit> search(const std::vector<Line>& lines, const std::vector<std::string>& queries,
                               bool contains, double w, double h) {
    std::vector<Hit> hits;
    size_t context_bytes = 0;
    std::vector<std::string> normalized_queries;
    normalized_queries.reserve(queries.size());
    for (const auto& query : queries) normalized_queries.push_back(normalize(query));
    for (const auto& line : lines) {
        const auto text = normalize(line.text);
        for (size_t query_index = 0; query_index < queries.size(); ++query_index) {
            const bool ok = contains ? text.find(normalized_queries[query_index]) != std::string::npos
                                     : text == normalized_queries[query_index];
            if (ok) {
                if (hits.size() >= MAX_RESULT_ITEMS)
                    throw std::runtime_error("Search produced too many results; narrow the query or PDF range.");
                if (line.text.size() > MAX_RESULT_CONTEXT_BYTES - context_bytes)
                    throw std::runtime_error("Search result text exceeds the 1 MiB safety limit; narrow the query.");
                context_bytes += line.text.size();
                hits.push_back({queries[query_index], line.text, line.page, line.box, 0, 0, w, h, !contains});
            }
        }
    }
    return hits;
}
static std::string num(double x) {
    std::ostringstream stream;
    stream << std::fixed << std::setprecision(6) << x;
    std::string value = stream.str();
    while (value.size() > 1 && value.back() == '0') value.pop_back();
    if (!value.empty() && value.back() == '.') value.pop_back();
    return value;
}
static std::string box_json(const Box& b) {
    return "[" + num(b.x0) + "," + num(b.y0) + "," + num(b.x1) + "," + num(b.y1) + "]";
}
static void write_json_atomically(const fs::path& output, const std::string& json) {
    const fs::path parent = output.parent_path().empty() ? fs::current_path() : output.parent_path();
    std::random_device random;
    for (int attempt = 0; attempt < 16; ++attempt) {
        std::ostringstream suffix;
        suffix << ".drawing-parser.tmp." << std::hex
               << (static_cast<std::uint64_t>(random()) << 32 | random());
        const fs::path temporary = parent / fs::u8path(suffix.str());
#ifdef _WIN32
        HANDLE file = CreateFileW(temporary.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                                  FILE_ATTRIBUTE_TEMPORARY | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (file == INVALID_HANDLE_VALUE) {
            const DWORD code = GetLastError();
            if (code == ERROR_FILE_EXISTS || code == ERROR_ALREADY_EXISTS) continue;
            throw std::system_error(static_cast<int>(code), std::system_category(), "Cannot create temporary JSON file");
        }
        bool ok = true;
        DWORD write_error = ERROR_SUCCESS;
        size_t offset = 0;
        while (offset < json.size()) {
            const DWORD chunk = static_cast<DWORD>(std::min<size_t>(json.size() - offset, MAXDWORD));
            DWORD written = 0;
            if (!WriteFile(file, json.data() + offset, chunk, &written, nullptr)) {
                write_error = GetLastError();
                ok = false;
                break;
            }
            if (written != chunk) {
                write_error = ERROR_WRITE_FAULT;
                ok = false;
                break;
            }
            offset += written;
        }
        if (ok && !FlushFileBuffers(file)) {
            write_error = GetLastError();
            ok = false;
        }
        if (!CloseHandle(file) && ok) {
            write_error = GetLastError();
            ok = false;
        }
        if (!ok) {
            DeleteFileW(temporary.c_str());
            throw std::system_error(static_cast<int>(write_error), std::system_category(), "Cannot write JSON file");
        }
        if (!MoveFileExW(temporary.c_str(), output.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
            const DWORD code = GetLastError();
            DeleteFileW(temporary.c_str());
            throw std::system_error(static_cast<int>(code), std::system_category(), "Cannot finalize JSON file");
        }
        return;
#else
        const int fd = ::open(temporary.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
        if (fd < 0) {
            if (errno == EEXIST) continue;
            throw std::system_error(errno, std::generic_category(), "Cannot create temporary JSON file");
        }
        size_t offset = 0;
        while (offset < json.size()) {
            const ssize_t written = ::write(fd, json.data() + offset, json.size() - offset);
            if (written <= 0) {
                const int code = errno;
                ::close(fd);
                ::unlink(temporary.c_str());
                throw std::system_error(code, std::generic_category(), "Cannot write JSON file");
            }
            offset += static_cast<size_t>(written);
        }
        if (::fsync(fd) != 0) {
            const int code = errno;
            ::close(fd);
            ::unlink(temporary.c_str());
            throw std::system_error(code, std::generic_category(), "Cannot flush JSON file");
        }
        if (::close(fd) != 0 || std::rename(temporary.c_str(), output.c_str()) != 0) {
            const int code = errno;
            ::unlink(temporary.c_str());
            throw std::system_error(code, std::generic_category(), "Cannot finalize JSON file");
        }
        return;
#endif
    }
    throw std::runtime_error("Could not allocate a unique temporary result filename.");
}
static std::string make_json(const std::string& filename, int pages, bool scanned,
                             const std::vector<Hit>& hits, const std::vector<Variant>& variants,
                             const std::vector<Dimension>& dimensions, const std::vector<Note>& materials,
                             const std::vector<Note>& requirements) {
    std::string out =
        "{\n  \"file\":\"" + json_escape(filename) + "\",\n  \"pages\":" + std::to_string(pages) +
        ",\n  \"is_scanned\":" + (scanned ? "true" : "false") + ",\n  \"identified_variants\":[";
    for (size_t i = 0; i < variants.size(); ++i) {
        const auto& v = variants[i];
        out += (i ? ",\n" : "\n");
        out += "    {\"identifier\":\"" + json_escape(v.name) + "\",\"page\":" + std::to_string(v.page) +
               ",\"bbox\":" + box_json(v.box) + ",\"text\":\"" + json_escape(v.context) + "\"}";
    }
    if (!variants.empty()) out += "\n  ";
    out += "],\n  \"dimension_candidates\":[";
    for (size_t i = 0; i < dimensions.size(); ++i) {
        const auto& d = dimensions[i];
        out += (i ? ",\n" : "\n");
        out += "    {\"value\":\"" + json_escape(d.value) + "\",\"page\":" + std::to_string(d.page) +
               ",\"bbox\":" + box_json(d.box) + ",\"context\":\"" + json_escape(d.context) +
               "\",\"status\":\"review_required\"}";
    }
    if (!dimensions.empty()) out += "\n  ";
    out += "],\n  \"material_candidates\":[";
    for (size_t i = 0; i < materials.size(); ++i) {
        const auto& n = materials[i];
        out += (i ? ",\n" : "\n");
        out += "    {\"page\":" + std::to_string(n.page) + ",\"bbox\":" + box_json(n.box) + ",\"text\":\"" +
               json_escape(n.text) + "\",\"status\":\"review_required\"}";
    }
    if (!materials.empty()) out += "\n  ";
    out += "],\n  \"technical_notes\":[";
    for (size_t i = 0; i < requirements.size(); ++i) {
        const auto& n = requirements[i];
        out += (i ? ",\n" : "\n");
        out += "    {\"category\":\"" + json_escape(n.category) + "\",\"page\":" + std::to_string(n.page) +
               ",\"bbox\":" + box_json(n.box) + ",\"text\":\"" + json_escape(n.text) +
               "\",\"status\":\"review_required\"}";
    }
    if (!requirements.empty()) out += "\n  ";
    out += "],\n  \"matches\":[";
    for (size_t i = 0; i < hits.size(); ++i) {
        const auto& v = hits[i];
        out += (i ? ",\n" : "\n");
        out += "    {\"query\":\"" + json_escape(v.query) + "\",\"text\":\"" + json_escape(v.text) +
               "\",\"page\":" + std::to_string(v.page) + ",\"bbox\":" + box_json(v.box) +
               ",\"normalized_bbox\":[" + num((v.box.x0 - v.page_x) / v.page_w) + "," +
               num((v.box.y0 - v.page_y) / v.page_h) + "," + num((v.box.x1 - v.page_x) / v.page_w) + "," +
               num((v.box.y1 - v.page_y) / v.page_h) + "],\"match_type\":\"" +
               (v.exact_line ? "exact_line" : "line_contains") + "\",\"role\":\"text_line\"}";
    }
    if (!hits.empty()) out += "\n  ";
    out +=
        "] ,\n  \"note\":\"Exact mode matches a full text line; --contains matches a line substring. Scanned "
        "PDFs require OCR. Confirm all engineering values manually.\"\n}\n";
    return out;
}
static int run_impl(const std::vector<std::string>& args) {
    if (args.size() == 2 && (args[1] == "--help" || args[1] == "-h")) {
        std::cout << "Usage: drawing_parser_cpp <pdf> [query ...] [--contains] [--out file.json]\n"
                     "Default search matches complete reconstructed text lines.\n"
                     "--contains enables substring search within each line.\n"
                     "Limits: 100 MiB PDF, 5000 pages, 20 MiB extracted text, 32 queries,\n"
                     "512 bytes per query, 16 KiB per text line, and 32 MiB JSON output.\n";
        return 0;
    }
    if (args.size() < 2) {
        std::cerr << "Usage: drawing_parser_cpp <pdf> [query ...] [--contains] [--out file.json]\n";
        return 2;
    }
    fs::path input = fs::u8path(args[1]), output;
    std::vector<std::string> queries;
    bool contains = false;
    bool output_seen = false;
    for (size_t i = 2; i < args.size(); ++i) {
        if (args[i] == "--contains")
            contains = true;
        else if (args[i] == "--out") {
            if (output_seen) {
                std::cerr << "--out may be specified only once.\n";
                return 2;
            }
            if (i + 1 >= args.size()) {
                std::cerr << "--out requires a file path.\n";
                return 2;
            }
            output_seen = true;
            output = fs::u8path(args[++i]);
        } else if (args[i].rfind("--", 0) == 0) {
            std::cerr << "Unknown option; use --help for supported parameters.\n";
            return 2;
        } else
            queries.push_back(args[i]);
    }
    std::vector<std::string> unique_queries;
    for (const auto& query : queries) {
        if (!is_valid_utf8(query)) {
            std::cerr << "Search queries must be valid UTF-8.\n";
            return 2;
        }
        if (query.size() > MAX_QUERY_BYTES) {
            std::cerr << "A query exceeds the 512-byte limit.\n";
            return 2;
        }
        if (normalize(query).empty()) {
            std::cerr << "Search queries cannot be empty.\n";
            return 2;
        }
        const auto key = normalize(query);
        const bool duplicate =
            std::any_of(unique_queries.begin(), unique_queries.end(),
                        [&](const std::string& existing) { return normalize(existing) == key; });
        if (!duplicate) unique_queries.push_back(query);
        if (unique_queries.size() > MAX_QUERY_COUNT) {
            std::cerr << "Too many queries; the limit is 32.\n";
            return 2;
        }
    }
    queries = std::move(unique_queries);
    if (!fs::exists(input) || !fs::is_regular_file(input)) {
        std::cerr << "PDF input does not exist.\n";
        return 2;
    }
    if (normalize(input.extension().u8string()) != ".pdf") {
        std::cerr << "Input file must have a .pdf extension.\n";
        return 2;
    }
    std::error_code file_error;
    const auto input_size = fs::file_size(input, file_error);
    if (file_error || input_size == 0) {
        std::cerr << "Cannot determine input PDF size or the file is empty.\n";
        return 2;
    }
    if (input_size > MAX_INPUT_BYTES) {
        std::cerr << "Input PDF exceeds the 100 MiB safety limit.\n";
        return 2;
    }
    if (!output.empty()) {
        if (normalize(output.extension().u8string()) != ".json") {
            std::cerr << "JSON output path must use the .json extension.\n";
            return 2;
        }
        std::error_code ec;
        const auto in_canonical = fs::weakly_canonical(input, ec);
        if (ec) {
            std::cerr << "Cannot resolve input path.\n";
            return 2;
        }
        const auto out_canonical = fs::weakly_canonical(output, ec);
        if (!ec && in_canonical == out_canonical) {
            std::cerr << "JSON output cannot overwrite the source PDF.\n";
            return 2;
        }
        if (fs::exists(output, ec) && !ec && fs::equivalent(input, output, ec) && !ec) {
            std::cerr << "JSON output cannot overwrite the source PDF.\n";
            return 2;
        }
        if (fs::exists(output, ec) && !ec && fs::is_directory(output, ec)) {
            std::cerr << "Output path points to a directory.\n";
            return 2;
        }
        const auto output_parent = output.parent_path().empty() ? fs::current_path() : output.parent_path();
        if (!fs::is_directory(output_parent, ec) || ec) {
            std::cerr << "Output directory does not exist or cannot be accessed.\n";
            return 2;
        }
    }
    std::unique_ptr<poppler::document> doc(poppler::document::load_from_file(path_utf8(input)));
    if (!doc || doc->is_locked()) {
        std::cerr << "Cannot open PDF (invalid, encrypted, or unsupported).\n";
        return 3;
    }
    const int page_count = doc->pages();
    if (page_count <= 0) {
        std::cerr << "PDF has no pages.\n";
        return 3;
    }
    if (page_count > MAX_PAGES) {
        std::cerr << "PDF exceeds the 5000-page safety limit.\n";
        return 3;
    }
    std::vector<Line> lines;
    std::vector<Box> page_bounds;
    size_t total_text_bytes = 0;
    bool scanned = true;
    for (int i = 0; i < page_count; ++i) {
        std::unique_ptr<poppler::page> page(doc->create_page(i));
        if (!page) {
            throw std::runtime_error("Could not load a page from the PDF.");
        }
        const auto bounds = page->page_rect();
        Box page_box{bounds.left(), bounds.top(), bounds.right(), bounds.bottom()};
        if (!valid_box(page_box)) throw std::runtime_error("PDF page has invalid dimensions.");
        page_bounds.push_back(page_box);
        auto page_lines = extract_lines(*page, i + 1);
        for (const auto& line : page_lines) {
            if (line.text.size() > MAX_TOTAL_TEXT_BYTES - total_text_bytes)
                throw std::runtime_error("PDF text exceeds the 20 MiB safety limit.");
            total_text_bytes += line.text.size();
            if (!normalize(line.text).empty()) scanned = false;
        }
        if (page_lines.size() > MAX_LINES_TOTAL - lines.size())
            throw std::runtime_error("PDF contains too many text lines to process safely.");
        lines.insert(lines.end(), page_lines.begin(), page_lines.end());
    }
    static const std::regex id_re(R"((вал|корпус)\s*\d+(?:\s*[-]\s*\d+)?)");
    static const std::regex dim_re(R"(\d+(?:[,.]\d+)?(?:\s*(?:±|\+/-|[+\-])\s*\d+(?:[,.]\d+)?)?)");
    std::vector<Variant> variants;
    std::vector<Dimension> dimensions;
    std::vector<Note> materials, requirements;
    size_t result_items = 0;
    size_t result_context_bytes = 0;
    const auto reserve_context = [&](const std::string& context) {
        if (context.size() > MAX_RESULT_CONTEXT_BYTES - result_context_bytes)
            throw std::runtime_error("Extracted record text exceeds the 1 MiB safety limit.");
        result_context_bytes += context.size();
    };
    const auto is_word_byte = [](unsigned char ch) { return ch >= 0x80 || std::isalnum(ch) || ch == '_'; };
    static const std::vector<std::string> requirement_terms = {
        "гост", "твердость", "шероховат", "не допускается", "проверять", "контроль",
        "термообработ", "азотирован", "покрыти"};
    for (const auto& line : lines) {
        const auto normalized_line = normalize(line.text);
        if (normalized_line.find("материал") != std::string::npos ||
            normalized_line.find("сталь") != std::string::npos ||
            normalized_line.find("чугун") != std::string::npos) {
            if (++result_items > MAX_RESULT_ITEMS)
                throw std::runtime_error("PDF produced too many extracted records.");
            reserve_context(line.text);
            materials.push_back({"material", line.text, line.page, line.box});
        }
        if (std::any_of(requirement_terms.begin(), requirement_terms.end(), [&](const std::string& term) {
                return normalized_line.find(term) != std::string::npos;
            })) {
            if (++result_items > MAX_RESULT_ITEMS)
                throw std::runtime_error("PDF produced too many extracted records.");
            reserve_context(line.text);
            requirements.push_back({"technical_requirement", line.text, line.page, line.box});
        }
        std::vector<std::pair<size_t, size_t>> identifier_spans;
        for (std::sregex_iterator it(normalized_line.begin(), normalized_line.end(), id_re), end; it != end; ++it) {
            const size_t start = static_cast<size_t>(it->position());
            const size_t finish = start + static_cast<size_t>(it->length());
            if ((start && is_word_byte(static_cast<unsigned char>(normalized_line[start - 1]))) ||
                (finish < normalized_line.size() &&
                 is_word_byte(static_cast<unsigned char>(normalized_line[finish]))))
                continue;
            if (++result_items > MAX_RESULT_ITEMS)
                throw std::runtime_error("PDF produced too many extracted records.");
            reserve_context(line.text);
            variants.push_back({it->str(), line.page, line.box, line.text});
            identifier_spans.emplace_back(static_cast<size_t>(it->position()),
                                          static_cast<size_t>(it->position() + it->length()));
        }
        for (std::sregex_iterator it(normalized_line.begin(), normalized_line.end(), dim_re), end; it != end; ++it) {
            const size_t start = static_cast<size_t>(it->position());
            const size_t finish = start + static_cast<size_t>(it->length());
            const bool part_of_identifier =
                std::any_of(identifier_spans.begin(), identifier_spans.end(),
                            [&](const auto& span) { return start >= span.first && finish <= span.second; });
            if (!part_of_identifier) {
                if (++result_items > MAX_RESULT_ITEMS)
                    throw std::runtime_error("PDF produced too many extracted records.");
                reserve_context(line.text);
                dimensions.push_back({it->str(), line.text, line.page, line.box});
            }
        }
    }
    auto hits = search(lines, queries, contains, 1, 1);
    for (auto& h : hits) {
        const auto& bounds = page_bounds.at(static_cast<size_t>(h.page - 1));
        h.box.x0 = std::clamp(h.box.x0, bounds.x0, bounds.x1);
        h.box.y0 = std::clamp(h.box.y0, bounds.y0, bounds.y1);
        h.box.x1 = std::clamp(h.box.x1, bounds.x0, bounds.x1);
        h.box.y1 = std::clamp(h.box.y1, bounds.y0, bounds.y1);
        h.page_x = bounds.x0;
        h.page_y = bounds.y0;
        h.page_w = bounds.x1 > bounds.x0 ? bounds.x1 - bounds.x0 : 1;
        h.page_h = bounds.y1 > bounds.y0 ? bounds.y1 - bounds.y0 : 1;
    }
    hits.erase(std::remove_if(hits.begin(), hits.end(), [](const Hit& hit) {
                   return !valid_box(hit.box);
               }), hits.end());
    auto filename = input.filename().u8string();
    if (!is_valid_utf8(filename)) throw std::runtime_error("PDF filename is not valid UTF-8.");
    auto json = make_json(filename, page_count, scanned, hits, variants, dimensions, materials, requirements);
    if (json.size() > MAX_JSON_BYTES) {
        std::cerr << "JSON output exceeds the 32 MiB safety limit. Narrow the search.\n";
        return 4;
    }
    if (output.empty())
        std::cout << json;
    else {
        write_json_atomically(output, json);
        std::cout << "Saved JSON result.\n";
    }
    return 0;
}
static int run(const std::vector<std::string>& args) {
    try {
        return run_impl(args);
    } catch (const std::exception& error) {
        std::cerr << "Parser error: " << json_escape(error.what()) << "\n";
        return 5;
    }
}
#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
    SetConsoleOutputCP(CP_UTF8);
    try {
        std::vector<std::string> args;
        args.reserve(static_cast<size_t>(argc));
        for (int i = 0; i < argc; ++i) args.push_back(wide_utf8(argv[i]));
        return run(args);
    } catch (const std::exception& error) {
        std::cerr << "Parser error: " << json_escape(error.what()) << "\n";
        return 5;
    }
}
#else
int main(int argc, char** argv) { return run(std::vector<std::string>(argv, argv + argc)); }
#endif
