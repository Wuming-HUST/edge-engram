#include "../native/edge_layout.hpp"
#include <cassert>
#include <numeric>
#include <fstream>
#include <utility>
using edge_engram::EdgeLayout;
int main(int argc, char** argv) {
    std::vector<std::uint32_t> map(EdgeLayout::pages);
    std::iota(map.begin(), map.end(), 0u);
    std::swap(map.front(), map.back());
    EdgeLayout split(map.data(), map.size(), 1);
    auto hot = split.locate(160003583);
    assert(hot.resident && hot.page_offset == 0 && hot.row_offset == 3968);
    auto cold = split.locate(32*4000000u);
    assert(!cold.resident && cold.page_offset == 16384000000ull);
    assert(!split.locate(0).resident);
    try { split.locate(160003584); return 1; } catch(const std::out_of_range&) {}
    if (argc == 2) {
        std::ifstream f(argv[1], std::ios::binary);
        if (!f.read(reinterpret_cast<char*>(map.data()), map.size()*4) || f.peek()!=EOF) return 2;
        EdgeLayout all(map.data(),map.size(),EdgeLayout::pages);
        EdgeLayout none(map.data(),map.size(),0);
        assert(all.locate(0).resident && !none.locate(0).resident);
        assert(none.locate(160003583).page_offset == 20480458752ull-4096);
    }
    map[1]=map[0];
    try { EdgeLayout bad(map.data(),map.size(),1); return 3; }
    catch(const std::invalid_argument&) {}
}
