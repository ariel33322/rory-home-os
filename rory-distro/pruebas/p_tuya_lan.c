#include "tuya_lan.h"
#include <unistd.h>
#include <assert.h>
int main(void) {
    assert(!psa_crypto_init());
    for(int v=33;v<=35;v++) {
        int fd[2];
        assert(!socketpair(AF_UNIX,SOCK_STREAM,0,fd));
        TySesion a={.v=v,.fd=fd[0],.sec=1}, b=a;
        b.fd=fd[1];
        TyByte data[TY_MAX+1];
        uint32_t cmd;
        for(int i=7;i<=16;i++) {
            assert(!ty_envia(&a,i,"{}",2));
            assert(ty_lee(&b,&cmd,data)==2 && cmd==(unsigned)i && !strcmp((char*)data,"{}"));
        }
        b.key[0]=1;
        assert(!ty_envia(&a,10,"{}",2));
        assert(ty_lee(&b,&cmd,data)<0);
        close(fd[0]); close(fd[1]);
    }
}
