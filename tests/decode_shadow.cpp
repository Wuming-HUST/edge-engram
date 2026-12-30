// Supply a NEW, non-existent path on a sparse-file and O_DIRECT capable filesystem.
#include "../native/decode_shadow.hpp"
#include <algorithm>
#include <cassert>
#include <numeric>
using namespace edge_engram;
int main(int argc,char** argv) {
    if (argc!=2) return 2;
    int fd=::open(argv[1],O_CREAT|O_EXCL|O_RDWR,0600);
    if (fd<0) return 3;
    struct Cleanup {const char* path; ~Cleanup(){::unlink(path);}} cleanup{argv[1]};
    if (::ftruncate(fd,DecodeShadow::bytes)) return 4;
    unsigned char page[4096];
    for(unsigned p=0;p<3;++p) {
        for(unsigned i=0;i<4096;++i) page[i]=p*32+i/128;
        if (::pwrite(fd,page,4096,p*4096)!=4096) return 5;
    }
    ::close(fd);
    DecodeShadow reader(argv[1]);
    std::vector<std::uint32_t> ranks(EdgeLayout::pages);
    std::iota(ranks.begin(),ranks.end(),0u);
    std::swap(ranks[0],ranks[1]);
    DecodeShadow::Ids ids{32,31,32,64,95,1,64,31,32,1,1,0,64,2,3,65};
    DecodeShadow::Codes oracle{},out{};
    for(unsigned i=0;i<16;++i) std::fill_n(oracle.data()+128*i,128,ids[i]);
    for(unsigned keep=0;keep<=3;++keep) {
        EdgeLayout map(ranks.data(),ranks.size(),keep);
        auto result=reader.read(map,ids,oracle,out);
        assert(out==oracle && result.pages==3-keep);
        if (keep==1) assert(result.rows==13);
        if (keep==0) {
            oracle[0]^=1;
            reader.read(map,ids,oracle,out);
            assert(out!=oracle);
            oracle[0]^=1;
        }
    }
}
