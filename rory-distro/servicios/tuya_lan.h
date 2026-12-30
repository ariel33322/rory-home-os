/* Tuya LAN 3.3/3.4/3.5. Socket TCP ya conectado con tiempos de espera.
 * El llamador inicializa PSA, cierra el socket ante cualquier error y borra
 * la sesión al terminar. Usar fuera del hilo de interfaz. */
#pragma once
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <arpa/inet.h>
#include <pthread.h>
#include <psa/crypto.h>

typedef unsigned char TyByte;
typedef struct { int fd, v; uint32_t sec; TyByte key[16]; } TySesion;
#define TY_MAX 8192
#define TY_MAC PSA_ALG_HMAC(PSA_ALG_SHA_256)

/* La biblioteca va sin soporte de hilos: aquí se entra de uno en uno. */
static pthread_mutex_t ty_m = PTHREAD_MUTEX_INITIALIZER;
static int ty_azar(TyByte *p,size_t n) {
    pthread_mutex_lock(&ty_m);
    int r=psa_generate_random(p,n)!=0;
    pthread_mutex_unlock(&ty_m);
    return r;
}
static int ty_crypto(const TyByte *key, psa_algorithm_t alg, int enc,
                     const TyByte *iv, const TyByte *ad, const TyByte *in,
                     size_t n, TyByte *out) {
    psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
    psa_key_id_t id;
    psa_set_key_type(&a, alg == TY_MAC ? PSA_KEY_TYPE_HMAC : PSA_KEY_TYPE_AES);
    psa_set_key_algorithm(&a, alg);
    psa_set_key_usage_flags(&a, alg == TY_MAC ? (enc ? PSA_KEY_USAGE_SIGN_MESSAGE : PSA_KEY_USAGE_VERIFY_MESSAGE)
                                             : (enc ? PSA_KEY_USAGE_ENCRYPT : PSA_KEY_USAGE_DECRYPT));
    pthread_mutex_lock(&ty_m);
    if (psa_import_key(&a,key,16,&id)) { pthread_mutex_unlock(&ty_m); return -1; }
    size_t len=0;
    psa_status_t rc;
    if (alg == TY_MAC)
        rc=enc ? psa_mac_compute(id,alg,in,n,out,32,&len) : psa_mac_verify(id,alg,in,n,out,32);
    else if (alg == PSA_ALG_GCM)
        rc=enc ? psa_aead_encrypt(id,alg,iv,12,ad,ad?14:0,in,n,out,n+16,&len)
               : psa_aead_decrypt(id,alg,iv,12,ad,14,in,n,out,n-16,&len);
    else
        rc=enc ? psa_cipher_encrypt(id,alg,in,n,out,n,&len) : psa_cipher_decrypt(id,alg,in,n,out,n,&len);
    psa_destroy_key(id);
    pthread_mutex_unlock(&ty_m);
    return rc ? -1 : 0;
}

static uint32_t ty_crc(const TyByte *p,size_t n) {
    uint32_t c=UINT32_MAX;
    while(n--) {
        c ^= *p++;
        for(int i=0;i<8;i++) c=(c>>1)^((c&1)?0xedb88320u:0);
    }
    return ~c;
}
static void ty_put(TyByte *p,uint32_t x) { x=htonl(x); memcpy(p,&x,4); }
static uint32_t ty_get(const TyByte *p) { uint32_t x; memcpy(&x,p,4); return ntohl(x); }
static int ty_io(int fd,TyByte *p,size_t n,int tx) {
    while(n) {
        ssize_t k=tx?send(fd,p,n,MSG_NOSIGNAL):recv(fd,p,n,0);
        if(k<=0) return -1;
        p+=k; n-=k;
    }
    return 0;
}
static const char *ty_ver(int v) { return v==33?"3.3":v==34?"3.4":"3.5"; }

static inline int ty_envia(TySesion *s,int cmd,const void *payload,size_t n) {
    TyByte b[TY_MAX+32]={0}, t[TY_MAX]={0};
    if(n>TY_MAX-96 || !s->sec) return -1;
    int g=s->v==35, mac=s->v==34, h=(cmd==7 || cmd==13)?15:0;
    int plain=h && s->v==33 ? 15:0;
    if(h) memcpy(plain?b+16:t,ty_ver(s->v),3);
    if(n) memcpy(t+h-plain,payload,n);
    n+=h-plain;
    ty_put(b,g?0x6699:0x55aa);
    ty_put(b+4+2*g,s->sec++);
    ty_put(b+8+2*g,cmd);
    if(g) {
        ty_put(b+14,n+28);
        if(ty_azar(b+18,12) || ty_crypto(s->key,PSA_ALG_GCM,1,b+18,b+4,t,n,b+30)) return -1;
        ty_put(b+46+n,0x9966);
        return ty_io(s->fd,b,n+50,1);
    }
    size_t pad=16-n%16;
    memset(t+n,pad,pad); n+=pad;
    if(ty_crypto(s->key,PSA_ALG_ECB_NO_PADDING,1,NULL,NULL,t,n,b+16+plain)) return -1;
    n+=plain;
    ty_put(b+12,n+(mac?36:8));
    n+=16;
    if(mac) {
        if(ty_crypto(s->key,TY_MAC,1,NULL,NULL,b,n,b+n)) return -1;
        n+=32;
    } else { ty_put(b+n,ty_crc(b,n)); n+=4; }
    ty_put(b+n,0xaa55);
    return ty_io(s->fd,b,n+4,1);
}

/* Devuelve longitud o -1. Salida terminada en cero incluso para JSON. */
static inline int ty_lee(TySesion *s,uint32_t *cmd,TyByte out[TY_MAX+1]) {
    TyByte b[TY_MAX+32],t[TY_MAX];
    int g=s->v==35, mac=s->v==34;
    size_t h=g?18:16;
    if(ty_io(s->fd,b,h,0) || ty_get(b)!=(g?0x6699u:0x55aau)) return -1;
    *cmd=ty_get(b+h-8);
    size_t n=ty_get(b+h-4);
    if(n>TY_MAX || n<(g?28u:mac?36u:8u) || ty_io(s->fd,b+h,n+4*g,0)) return -1;
    TyByte *p=b+h;
    if(g) {
        if(ty_get(p+n)!=0x9966 || ty_crypto(s->key,PSA_ALG_GCM,0,p,b+4,p+12,n-12,t)) return -1;
        p=t; n-=28;
        if(n>=4 && !memcmp(p,"\0\0\0",3)) { p+=4; n-=4; }
    } else {
        if(ty_get(p+n-4)!=0xaa55) return -1;
        n-=mac?36:8;
        if(mac ? ty_crypto(s->key,TY_MAC,0,NULL,NULL,b,h+n,p+n)!=0 : ty_crc(b,h+n)!=ty_get(p+n)) return -1;
        if(n>=4 && !memcmp(p,"\0\0\0",3) && (n%16==4 || (n>=19 && !memcmp(p+4,"3.3",3)))) { p+=4; n-=4; }
        if(s->v==33 && n%16==15 && !memcmp(p,"3.3",3)) { p+=15; n-=15; }
        if(n) {
            if(n%16 || ty_crypto(s->key,PSA_ALG_ECB_NO_PADDING,0,NULL,NULL,p,n,t)) return -1;
            size_t pad=t[n-1];
            if(!pad || pad>16) return -1;
            for(size_t i=0;i<pad;i++) if(t[n-1-i]!=pad) return -1;
            p=t; n-=pad;
        }
    }
    if(n>=15 && *cmd!=4 && !memcmp(p,ty_ver(s->v),3)) { p+=15; n-=15; }
    memcpy(out,p,n); out[n]=0;
    return (int)n;
}

static inline int ty_inicia(TySesion *s,int fd,int version,const TyByte key[16]) {
    if(version<33 || version>35) return -1;
    *s=(TySesion){.fd=fd,.v=version,.sec=1};
    memcpy(s->key,key,16);
    if(version==33) return 0;
    TyByte nonce[16],reply[TY_MAX+1],tag[32],x[16],derived[32];
    uint32_t cmd;
    if(ty_azar(nonce,16) || ty_envia(s,3,nonce,16) ||
       ty_lee(s,&cmd,reply)<48 || cmd!=4 ||
       ty_crypto(key,TY_MAC,0,NULL,NULL,nonce,16,reply+16) ||
       ty_crypto(key,TY_MAC,1,NULL,NULL,reply,16,tag) || ty_envia(s,5,tag,32)) return -1;
    for(int i=0;i<16;i++) x[i]=nonce[i]^reply[i];
    int rc=ty_crypto(key,version==34?PSA_ALG_ECB_NO_PADDING:PSA_ALG_GCM,1,nonce,NULL,x,16,derived);
    explicit_bzero(x,sizeof x);
    if(rc) return -1;
    memcpy(s->key,derived,16);
    explicit_bzero(derived,sizeof derived);
    return 0;
}
