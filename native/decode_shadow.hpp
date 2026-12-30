#pragma once
// Linux TP1 Decode sidecar. Run in a persistent I/O worker, never the replay thread.
// One instance per worker. The caller owns the layout and the resident oracle.
// The oracle must already be in original row order, independent of SSD data.
#include "edge_layout.hpp"
#include <array>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <stdexcept>
#include <system_error>
#include <sys/stat.h>
#include <unistd.h>

namespace edge_engram {
class DecodeShadow {
public:
    using Ids = std::array<std::uint32_t,16>;
    using Codes = std::array<unsigned char,16*128>;
    static constexpr std::uint64_t bytes = std::uint64_t(EdgeLayout::pages)*4096;
    struct Result { unsigned pages; unsigned rows; };
private:
    int fd_;
    alignas(4096) unsigned char page_[4096];
public:
    explicit DecodeShadow(const char* path) : fd_(::open(path,O_RDONLY|O_CLOEXEC|O_DIRECT)) {
        if (fd_<0) throw std::system_error(errno,std::generic_category(),"open direct");
        struct stat st{};
        if (::fstat(fd_,&st) || !S_ISREG(st.st_mode) || st.st_size!=off_t(bytes)) {
            ::close(fd_);
            throw std::runtime_error("expected complete flat INT8 code file");
        }
    }
    DecodeShadow(const DecodeShadow&)=delete;
    DecodeShadow& operator=(const DecodeShadow&)=delete;
    ~DecodeShadow(){ ::close(fd_); }

    // QD=1 reference. Gather cold bytes in original positions, keeping hot bytes
    // from the oracle. Never feed this shadow result into the model.
    Result read(const EdgeLayout& layout,const Ids& ids,const Codes& oracle,Codes& shadow) {
        if (&shadow==&oracle) throw std::invalid_argument("aliased oracle");
        std::array<PageLocation,16> loc;
        for (unsigned i=0;i<16;++i) loc[i]=layout.locate(ids[i]);
        shadow=oracle;
        Result out{};
        std::array<bool,16> done{};
        for (unsigned i=0;i<16;++i) {
            if (done[i] || loc[i].resident) continue;
            ssize_t n;
            do {
                n=::pread(fd_,page_,4096,off_t(loc[i].page_offset));
            } while(n<0 && errno==EINTR);
            if (n<0) throw std::system_error(errno,std::generic_category(),"pread direct");
            if (n!=4096) throw std::runtime_error("short direct read");
            ++out.pages;
            for (unsigned j=i;j<16;++j) {
                if (loc[j].resident || loc[j].page_offset!=loc[i].page_offset) continue;
                std::memcpy(shadow.data()+128*j,page_+loc[j].row_offset,128);
                done[j]=true;
                ++out.rows;
            }
        }
        return out; // compare shadow==oracle after timing, before storage reuse
    }
};
} // namespace edge_engram
