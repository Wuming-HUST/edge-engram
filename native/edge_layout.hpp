#pragma once
// TP1 global Code rows. Input rank map is little-endian uint32 per original page.
#include <cstdint>
#include <cstddef>
#include <stdexcept>
#include <vector>

namespace edge_engram {
struct PageLocation {
    bool resident;
    std::uint64_t page_offset;  // compact DDR pool or original flat SSD file
    std::uint32_t row_offset;
};

class EdgeLayout {
    const std::uint32_t* ranks_;
    std::uint32_t keep_;
public:
    static constexpr std::uint32_t pages = 5000112;
    static constexpr std::uint32_t page_size = 4096;
    static constexpr std::uint32_t rows_per_page = 32;
    // Caller owns the immutable rank array for this object's entire lifetime.
    EdgeLayout(const std::uint32_t* ranks, std::size_t length, std::uint32_t keep)
        : ranks_(ranks), keep_(keep) {
        if (!ranks || length != pages || keep > pages) throw std::invalid_argument("rank map size");
        std::vector<bool> seen(pages);
        for (std::size_t p = 0; p < length; ++p) {
            auto r = ranks[p];
            if (r >= pages || seen[r]) throw std::invalid_argument("rank map permutation");
            seen[r] = true;
        }
    }
    PageLocation locate(std::uint32_t global_row) const {
        if (global_row >= pages * rows_per_page) throw std::out_of_range("row id");
        const auto page = global_row / rows_per_page;
        const auto rank = ranks_[page];
        const bool resident = rank < keep_;
        return {resident, std::uint64_t(resident ? rank : page)*page_size,
                global_row % rows_per_page * 128};
    }
};
} // namespace edge_engram
