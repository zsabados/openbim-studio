// SPDX-License-Identifier: AGPL-3.0-or-later
// Viewport C++. Janela Qt nativa (QWindow) desenhada com QRhi por
// thread própria do C++, embutida numa janela PySide6 por contêiner de janela. C++ PURO: só Qt e std, nenhum include de Python;
// um executável Qt sem Python liga este arquivo. A ponte é ponte_viewport.cpp. Posse: o Python é o dono do `Viewport` e dos arrays que
// entrega (só emprestados durante a chamada); o C++ nunca guarda endereço do Python. Mutexes: `Motor::m_` ANTES de `DadosCena::m_` (cena.h). Contratos:
//  - A thread nunca chama Python, nunca espera a thread da janela e nunca lê QPointer: ela só usa o `Motor` (estado compartilhado,
//    com mutex) e o QWindow/QOffscreenSurface crus que a `Janela` entrega em `ligar`. A vida da thread está presa à da janela:
//    ~Janela, SurfaceAboutToBeDestroyed e aboutToQuit param a thread (e esperam). A janela é a dona da QOffscreenSurface.
//  - Recursos da placa são criados e destruídos NA thread de desenho. Nenhum método da janela é sobrescrito em Python.
//  - Windows : nenhuma espera da thread da janela pela de desenho fica sem bombear mensagens (`esperar_ate`,
//    `parar`, `soltar_superficie`, `capturar`); o `join` só vem depois do sinal `terminou_` do fim de `laco()`. Se a soltura da swapchain
//    estourar 3 s, a swapchain é marcada perdida: a thread nunca mais a toca e `solturas_atrasadas` sobe.
//  - Ritmo de 60 quadros/s; no Windows, timeBeginPeriod(1) (passo de relógio de 1 ms em vez de 15,6 ms; achado 5).
//  - Perda de dispositivo (FrameOpDeviceLost ou `perder_contexto`): a QRhi é recriada na thread e a cópia compacta é reenviada.
//  - Cena: fila de lotes, cópia compacta, sequência e caixa vivem em `cena.*` (mutex próprio). Aqui só o envio à placa: orçamento por quadro
//    (`ORCAMENTO_BYTES`, ~4 ms), lotes grandes partidos em fatias; a sequência de um quadro = maior prefixo contínuo de lotes já NA placa.
#pragma once
#include "camera.h"
#include "cena.h"
#include <QGuiApplication>
#include <QMatrix4x4>
#include <QOffscreenSurface>
#include <QPlatformSurfaceEvent>
#include <QPointer>
#include <QResizeEvent>
#include <QScreen>
#include <QThread>
#include <QWidget>
#include <QWindow>
#include <rhi/qrhi.h>
#include <rhi/qrhi_platform.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include "selecao.h"
#include "tampa.h"
#include <stdexcept>
#include <thread>
#include <tuple>
#ifdef Q_OS_WIN
#  define WIN32_LEAN_AND_MEAN
#  define NOMINMAX
#  include <windows.h>
#  include <d3d11.h>
#  include <timeapi.h>
#endif
namespace obim {
using Rel = std::chrono::steady_clock;
double agora_ms();  // motor.cpp
extern const unsigned char QSB_VERT[], QSB_FRAG[], QSB_DVERT[], QSB_DFRAG[], QSB_TFRAG[], QSB_CVERT[], QSB_CFRAG[], QSB_CTFRAG[], QSB_CDVERT[], QSB_LVERT[], QSB_LFRAG[]; extern const size_t QSB_VERT_N, QSB_FRAG_N, QSB_DVERT_N, QSB_DFRAG_N, QSB_TFRAG_N, QSB_CVERT_N, QSB_CFRAG_N, QSB_CTFRAG_N, QSB_CDVERT_N, QSB_LVERT_N, QSB_LFRAG_N;  // motor.cpp (QSB de viewport_qrhi/shaders, embutidos pelo CMake)
struct Estatisticas { size_t bytes_copia, lotes, triangulos, vertices; int64_t fatias_enviadas; int triangulos_na_placa, contextos, superficies_soltas, solturas_atrasadas, paradas_atrasadas; size_t nao_partidos, pecas_maiores_que_c; int64_t geracao, quadros_destaque, quadros_com_corte; int triangulos_tampa; int64_t cascas_tampa_descartadas; double ultimo_tempo_tampa_ms; uint64_t tampa_versao, versao_corte; };
constexpr size_t ORCAMENTO_BYTES = 2u << 20;  // por quadro (cabe em ~1 ms no software); lote maior é partido em fatias
constexpr auto ORCAMENTO_TEMPO = std::chrono::milliseconds(4);
constexpr auto LIMITE_PARAR = std::chrono::seconds(5);  // Espera máxima de Motor::parar() pela thread de desenho (depois, abandono controlado)

struct ChaveTampa {
  uint64_t cortev = 0;
  std::vector<std::shared_ptr<Dados>> pos;
  bool operator==(const ChaveTampa& o) const {
    if (cortev != o.cortev || pos.size() != o.pos.size()) return false;
    for (size_t i = 0; i < pos.size(); ++i) if (pos[i].get() != o.pos[i].get()) return false;
    return true;
  }
  bool operator!=(const ChaveTampa& o) const { return !(*this == o); }
};
struct FaixaTampa { std::string guid; uint32_t pi = 0, ni = 0; };
struct DadosTampaLote {
  std::vector<VerticeTampa> vertices;
  std::vector<uint32_t> indices;
  std::vector<FaixaTampa> objs;
  int64_t cascas_descartadas = 0;
};
struct PedidoTampa {
  ChaveTampa chave;
  std::vector<std::array<double, 4>> planos;
  uint64_t seq = 0;
};
struct ResultadoTampaMotor {
  ChaveTampa chave;
  std::vector<std::shared_ptr<DadosTampaLote>> lotes;
  int triangulos = 0;
  int64_t cascas_descartadas = 0;
  double tempo_ms = 0.0;
  uint64_t cortev = 0;
  bool valido = false;
};
struct EstadoTampa {
  std::mutex mt;  // mutex folha da tampa: nunca segurado junto com m_, ms_, mc_ ou DadosCena::m_
  std::condition_variable cv;
  bool sair = false, tem_pedido = false;
  std::atomic<bool> cancelar{false};
  std::atomic<uint64_t> seq_enviada{0};
  PedidoTampa pedido;
  ResultadoTampaMotor resultado;
  uint64_t cache_cortev = ~0ull;
  std::vector<std::pair<std::shared_ptr<Dados>, std::shared_ptr<DadosTampaLote>>> cache;
  std::function<void()> acordar;
};

class Motor : public std::enable_shared_from_this<Motor> {  // a thread de desenho guarda um shared_ptr do Motor: o abandono não deixa ponteiro solto
 public:
  std::atomic<bool> exposta{false}, soltar{false}, perder{false}, parar_{false}, perdida_{false}, terminou_{true};
  std::atomic<int> contextos{0}, tri_placa{0}, superficies_soltas{0}, solturas_atrasadas{0}, paradas_atrasadas{0}, trava_ms_{0};  // trava_ms_: gancho de teste (travar_desenho_teste)
  std::atomic<bool> abandonada_{false};  // a thread atual estourou LIMITE_PARAR e foi solta (detach); só a própria thread termina o que falta
  std::atomic<int64_t> fatias_{0};
  // O que o último quadro APRESENTADO usou (câmera aplicada, tamanho real do backbuffer, plano perto), gravado junto, sob um só mutex folha (`mc_`),
  // depois do endFrame; a seleção lê tudo de uma vez (nunca câmera de um quadro com tamanho de outro).
  struct Quadro { Camera c; int larg = 0, alt = 0; double perto = 0.05; bool ok = false; };
  std::mutex mc_; Quadro quadro_;
  std::atomic<double> dpr_{1.0}, escala_teste_{0.0};  // dpr_: devicePixelRatio da janela (atualizado na thread da janela); escala_teste_ > 0 o substitui (gancho de teste)
  // N9c: seleção e estilo do destaque (o Python manda; o C++ não tem cópia das constantes). `ms_` é mutex folha. Estilo não definido (esp_ 0): sem destaque.
  std::mutex ms_; std::set<std::string> sel_, ocultos_; std::map<std::string, float> transparentes_; float cd_[3] = {0, 0, 0}, cc_[3] = {0, 0, 0}; int esp_ = 0; uint64_t selv_ = 0, ocultosv_ = 0, transpv_ = 0, estilov_ = 0; std::array<float, 24> planos_{}; int nplanos_ = 0; uint64_t cortev_ = 0; Rel::time_point t_corte_mudou_{}; bool tampa_ativa_ = false; uint64_t tampav_ = 0; std::vector<float> linhas_; uint64_t linhasv_ = 0;  // selv_/ocultosv_/transpv_/estilov_/cortev_/tampav_/linhasv_: sobem a cada troca (chave do cache do desenho)
  std::atomic<int64_t> quadros_dest{0}, quadros_corte{0};  // quadros apresentados que rodaram o desenho do destaque e com variante de corte ativa
  std::atomic<uint64_t> tampa_versao_placa_{0}, expose_v_{1};
  std::atomic<bool> sob_demanda_{true};
  DadosCena cena_;  // fila de lotes, cópia compacta, sequência e caixa; o Python entra direto, com mutex próprio
  explicit Motor(bool gl) : gl_(gl) {
    const char* env = std::getenv("OBIM_RENDER_CONTINUO");
    sob_demanda_ = !(env && std::strcmp(env, "1") == 0);
  }
  void acordar() {
    { std::lock_guard<std::mutex> l(m_acorda_); ++pedido_; }
    cv_acorda_.notify_one();
  }
  void definir_sob_demanda(bool ativa) { sob_demanda_ = ativa; acordar(); }
  std::shared_ptr<EstadoTampa> et_ = std::make_shared<EstadoTampa>();
  ~Motor() {  // pode rodar NA thread de desenho (último dono = o shared_ptr dela): aí não há join de si mesma
    parar_tampa();
    if (th_.get_id() == std::this_thread::get_id()) th_.detach(); else parar();
  }
  void ligar(QWindow* w, QOffscreenSurface* fb) { std::lock_guard<std::mutex> l(m_); win_ = w; fb_ = fb; fmt_ = w->format(); }
  void desligar() { parar(); std::lock_guard<std::mutex> l(m_); win_ = nullptr; fb_ = nullptr; }
  void iniciar() {  // qualquer thread (th_m_ guarda th_)
    { std::lock_guard<std::mutex> l(m_); if (!win_) return; }
    std::lock_guard<std::mutex> lt(th_m_);
    if (th_.joinable()) return;
    if (abandonada_) { if (!terminou_) return; abandonada_ = false; }  // thread abandonada ainda presa: não inicia outra por cima
    parar_ = false; perdida_ = false; terminou_ = false;
    { std::lock_guard<std::mutex> l(m_); rodando_ = true; }
    th_ = std::thread([self = shared_from_this()] { self->laco(); });
  }
  void parar_tampa() {
    // Regra de mutex: th_t_m_ sempre antes de et_->mt; et_->mt nao e segurado no join() (o worker precisa dele para sair e nunca pega th_t_m_).
    std::lock_guard<std::mutex> lt(th_t_m_);
    et_->cancelar = true;
    ++et_->seq_enviada;
    {
      std::lock_guard<std::mutex> l(et_->mt);
      et_->sair = true; et_->tem_pedido = false; et_->cv.notify_all();
    }
    if (th_tampa_.joinable()) th_tampa_.join();
    std::lock_guard<std::mutex> l(et_->mt);
    et_->sair = false; et_->cancelar = false;
  }
  void parar() {  // espera a thread; idempotente; qualquer thread. Bombeia mensagens até `terminou_`; só então faz o join.
    parar_tampa();
    parar_ = true;
    acordar();
    if (abandonada_) return;  // thread já abandonada (e ainda presa): nada a esperar, nem a contar de novo
    const auto fim = Rel::now() + LIMITE_PARAR;
    while (!terminou_) {
      if (Rel::now() >= fim) { abandonar(); return; }
      bombear(); std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    { std::lock_guard<std::mutex> lt(th_m_); if (th_.joinable()) th_.join(); }
    parar_tampa();
    std::lock_guard<std::mutex> l(m_); rodando_ = false;
  }
  bool viva() { std::lock_guard<std::mutex> l(m_); return rodando_; }
  void soltar_superficie() {  // SurfaceAboutToBeDestroyed: a thread solta a swapchain e confirma (espera curta)
    std::unique_lock<std::mutex> l(m_);
    exposta = false;
    if (!rodando_) return;
    solto_ = false; soltar = true;
    acordar();
    if (!esperar_ate(l, std::chrono::seconds(3), [&] { return solto_ || !rodando_; })) {
      perdida_ = true; ++solturas_atrasadas;  // a thread nunca mais toca nesta swapchain (corrida mínima com o fim da soltura: aceita)
    }
  }
  // --- cena (thread da janela / Python) ---
  ControleCamera cam_;  // entradas da thread da janela só enfileiram; a thread de desenho aplica (camera.h)
  Estatisticas estatisticas() {
    Totais t; int64_t fat, qd, qc; int tp, cx, ss, sa, pa;
    {
      std::lock_guard<std::mutex> l(m_);  // Motor::m_ e, dentro de totais(), DadosCena::m_: sempre nesta ordem
      t = cena_.totais();
      fat = fatias_.load(); tp = tri_placa.load(); cx = contextos.load(); ss = superficies_soltas.load();
      sa = solturas_atrasadas.load(); pa = paradas_atrasadas.load(); qd = quadros_dest.load(); qc = quadros_corte.load();
    }
    uint64_t vc = 0; bool ta = false;
    { std::lock_guard<std::mutex> l(ms_); vc = cortev_; ta = tampa_ativa_; }
    int tt = 0; int64_t ctd = 0; double tms = 0.0; uint64_t tv = vc;
    if (ta) {
      {
        std::lock_guard<std::mutex> l(et_->mt);
        if (et_->resultado.valido) {
          tt = et_->resultado.triangulos; ctd = et_->resultado.cascas_descartadas;
          tms = et_->resultado.tempo_ms;
        }
      }
      tv = tampa_versao_placa_.load();
    }
    return {t.bytes, t.lotes, t.triangulos, t.vertices, fat, tp, cx, ss, sa, pa, t.nao_partidos, t.pecas_maiores_que_c, t.ger, qd, qc, tt, ctd, tms, tv, vc};
  }
  std::vector<std::tuple<double, int64_t>> relogio() {
    std::vector<std::tuple<double, int64_t>> r; size_t n;
    auto copia = std::make_unique<decltype(anel_)>();
    { std::lock_guard<std::mutex> l(mq_); *copia = anel_; n = n_; }  // o mutex só cobre a cópia do anel; a conversão para lista fica fora dele
    for (size_t k = n > copia->size() ? n - copia->size() : 0; k < n; ++k) r.push_back((*copia)[k % copia->size()]);
    return r;
  }
  std::tuple<int, int, std::string> capturar() {  // pede à thread o próximo quadro e espera (sem o bloqueio do interpretador)
    std::unique_lock<std::mutex> l(m_);
    if (!rodando_) throw std::runtime_error("viewport parada: não há quadro para capturar");
    cap_pronta_ = false; cap_pedida_ = true;
    acordar();
    if (!esperar_ate(l, std::chrono::seconds(8), [&] { return cap_pronta_ || !rodando_; }) || !cap_pronta_) {
      cap_pedida_ = false; throw std::runtime_error("captura sem quadro (janela escondida ou thread parada)");
    }
    return {cap_w_, cap_h_, std::move(cap_)};
  }
  std::string info() { std::lock_guard<std::mutex> l(m_); return info_; }
  bool software() const { return software_.load(); }  // true: sem placa de vídeo compatível, o desenho está sendo feito por software
  std::string aviso() const {  // texto pronto para mostrar ao usuário; vazio quando a placa de vídeo é usada
    return software_.load() ? "Sem placa de vídeo compatível: o desenho está sendo feito por software e fica mais lento." : "";
  }

 private:
  void abandonar() {  // A thread de desenho não saiu em LIMITE_PARAR (no Windows com WARP, `~QRhi` pode parar para sempre): solta a thread, conta uma vez
    parar_tampa();
    bool ja;
    { std::lock_guard<std::mutex> lt(th_m_); if (th_.joinable()) th_.detach(); ja = abandonada_.exchange(true); }  // juntos: `iniciar` nunca vê th_ solta com abandonada_ falso
    if (ja) return;
    ++paradas_atrasadas;
    std::lock_guard<std::mutex> l(m_);
    rodando_ = false; info_ += " | AVISO: a thread de desenho não terminou em " + std::to_string(LIMITE_PARAR.count()) + " s e foi abandonada (vazamento controlado)"; cv_.notify_all();
  }
  static void bombear() {  // Windows: atende mensagens enviadas (SendMessage) por outras threads, sem retirar nada da fila
#ifdef Q_OS_WIN
    MSG msg; PeekMessageW(&msg, nullptr, 0, 0, PM_NOREMOVE | PM_QS_SENDMESSAGE);
#endif
  }
  template <class P> bool esperar_ate(std::unique_lock<std::mutex>& l, std::chrono::milliseconds total, P pred) {  // espera curta (≤10 ms) + bombeio
    const auto fim = Rel::now() + total;
    while (!pred()) {
      if (Rel::now() >= fim) return false;
      cv_.wait_for(l, std::chrono::milliseconds(10), pred);
#ifdef Q_OS_WIN
      if (!pred()) { l.unlock(); bombear(); l.lock(); }  // sem o mutex: o tratador da mensagem pode voltar ao Motor
#endif
    }
    return true;
  }
  struct L { std::unique_ptr<QRhiBuffer> vb, ib; quint32 n = 0; };
  struct Pend { std::shared_ptr<Dados> d; L e; size_t voff = 0, ioff = 0; size_t pos = 0; };  // lote em envio, em fatias; `pos`: posição dele na cena
  struct Slot { std::shared_ptr<Dados> d; L e; };  // o que está (ou ficou pronto) na placa numa posição da cena
  struct Gpu {  // a ordem importa: o destruidor libera de baixo para cima e a QRhi por último
    std::unique_ptr<QRhi> rhi; std::unique_ptr<QRhiSwapChain> sc; std::unique_ptr<QRhiRenderBuffer> ds;
    std::unique_ptr<QRhiRenderPassDescriptor> rp; std::unique_ptr<QRhiBuffer> ub, ubc; std::unique_ptr<QRhiShaderResourceBindings> srb;
    std::unique_ptr<QRhiGraphicsPipeline> pipe, pipe_c, pipe_tampa; bool pronta = false;
    struct Sel { const L* e; uint32_t pi, ni; float alfa; };  // peça selecionada que já está na placa (cache; ponteiros valem enquanto `pos` não muda)
    std::vector<Sel> dsel; std::vector<const Dados*> sel_pos; uint64_t sel_v = ~0ull, sel_oc_v = ~0ull, sel_tr_v = ~0ull; bool sel_vazia = true, sel_tem_opaca = false, sel_tem_transp = false;
    struct Faixa { uint32_t pi, ni; };  // faixas de índices visíveis quando há peças ocultas ou transparentes
    std::vector<std::vector<Faixa>> docultos; std::vector<const Dados*> oc_pos; uint64_t oc_v = ~0ull, oc_tv = ~0ull; bool tem_ocultos = false;
    struct Transp { const L* e; uint32_t pi, ni, slot; };
    std::vector<Transp> dtransp; std::vector<float> alfas_t; std::vector<const Dados*> tr_pos; uint64_t tr_v = ~0ull, tr_oc_v = ~0ull, tr_sel_v = ~0ull; bool tr_vazia = true, tr_com_esp = false;
    std::unique_ptr<QRhiBuffer> ubt; std::unique_ptr<QRhiShaderResourceBindings> srbt; std::unique_ptr<QRhiGraphicsPipeline> pipe_t, pipe_t_c, pipe_tampa_t; int passo_t = 0;
    std::unique_ptr<QRhiBuffer> ubd; std::unique_ptr<QRhiShaderResourceBindings> srbd; int passo_d = 0;  // destaque: 9 blocos de 112 bytes (offset dinâmico)
    std::unique_ptr<QRhiGraphicsPipeline> pip_fill, pip_fill_t, pip_mask, pip_ring, pip_fill_c, pip_fill_t_c, pip_mask_c, pip_ring_c, pip_fill_tampa, pip_fill_t_tampa;  // preenchimento (opaco e transparente), máscara de estêncil, contorno fora da máscara (normais, variantes com corte e tampa)
    std::unique_ptr<QRhiGraphicsPipeline> pipe_l; std::unique_ptr<QRhiBuffer> vbl; quint32 nl_ = 0; uint64_t lv_ = ~0ull;  // linhas de sobreposição (1 px, sem profundidade, sem corte)
    // T30b2: a placa é uma visão POR POSIÇÃO do instantâneo da cena. `pos`: o que o desenho usa (completo); `prontos`: versões novas já completas à espera da
    // entrada atômica; `pend`: a que está sendo enviada. Tudo some junto com a placa: a perda de contexto reenvia tudo.
    std::vector<Slot> pos; std::map<size_t, Slot> prontos; Pend pend; int64_t ger = -1;
    ChaveTampa tampa_chave_pedida; uint64_t tampav_pedida = 0, tampa_cortev_visto = 0; bool tampa_ativa = false;
    struct TampaGpu {
      std::unique_ptr<QRhiBuffer> vb, ib; quint32 n = 0;
      ChaveTampa chave; std::vector<std::vector<FaixaTampa>> objs;
    } tampa;
    struct PendTampa {
      bool ativa = false; ChaveTampa chave; std::vector<VerticeTampa> v; std::vector<uint32_t> i;
      std::vector<std::vector<FaixaTampa>> objs; std::unique_ptr<QRhiBuffer> vb, ib;
      quint32 n = 0; size_t voff = 0, ioff = 0;
    } pend_tampa;
    struct TampaTransp { uint32_t pi, ni, slot; };
    struct TampaSel { uint32_t pi, ni; float alfa; };
    bool tampa_ok = false; uint64_t tampa_seq = 0, tampa_cache_seq = ~0ull, tampa_oc_v = ~0ull, tampa_tr_v = ~0ull, tampa_sel_v = ~0ull; bool tampa_com_esp = false;
    std::vector<const Dados*> tampa_oc_pos; std::vector<Faixa> tampa_opacas; std::vector<TampaTransp> tampa_transp; std::vector<TampaSel> tampa_sel; bool tampa_sel_tem_opaca = false, tampa_sel_tem_transp = false;
    uint64_t expose_v = ~0ull, cam_v = ~0ull, corte_v = ~0ull, tampa_v = ~0ull, estilo_v = ~0ull;
    int64_t cena_ger = -1, cena_ver = -1;
    bool envio_pendente = false, tampa_envio_pendente = false, frame_retry = false, rb_pendente = false;
  };
  bool criar(Gpu& g) {
    QRhi::Flags fl;  // renderizador por software só com a variável do Qt (o CI a liga no WARP)
    if (qEnvironmentVariableIntValue("QSG_RHI_PREFER_SOFTWARE_RENDERER") != 0) fl |= QRhi::PreferSoftwareRenderer;
    QWindow* w; QOffscreenSurface* fb; QSurfaceFormat fmt;
    { std::lock_guard<std::mutex> l(m_); w = win_; fb = fb_; fmt = fmt_; }
    if (!w) return false;
    auto abrir = [&](QRhi::Flags f) {
      if (gl_) { QRhiGles2InitParams p; p.fallbackSurface = fb; p.window = w; p.format = fmt; g.rhi.reset(QRhi::create(QRhi::OpenGLES2, &p, f)); }
#ifdef Q_OS_WIN
      else { QRhiD3D11InitParams p; g.rhi.reset(QRhi::create(QRhi::D3D11, &p, f)); }
#endif
    };
    software_ = false;  // sem aviso velho se a criação falhar
    abrir(fl);
    bool refeito = false;
#ifdef Q_OS_WIN
    if (!g.rhi && !gl_ && !fl.testFlag(QRhi::PreferSoftwareRenderer)) { abrir(fl | QRhi::PreferSoftwareRenderer); refeito = true; }  // sem placa (máquina virtual, área de trabalho remota): WARP; no OpenGL o Qt ignora o pedido
#endif
    if (!g.rhi) return false;
    const QRhiDriverInfo di = g.rhi->driverInfo();  // o aviso só vale quando o dispositivo de fato é de software
    const QString nome = di.deviceName;
    software_ = refeito || di.deviceType == QRhiDriverInfo::CpuDevice || nome.contains("llvmpipe", Qt::CaseInsensitive) ||
                nome.contains("softpipe", Qt::CaseInsensitive) || nome.contains("SwiftShader", Qt::CaseInsensitive) ||
                nome.contains("Microsoft Basic Render", Qt::CaseInsensitive);
    { std::lock_guard<std::mutex> l(m_); info_ = std::string(g.rhi->backendName()) + " | " + g.rhi->driverInfo().deviceName.toStdString(); }
    g.sc.reset(g.rhi->newSwapChain()); g.sc->setWindow(w); g.sc->setFlags(QRhiSwapChain::UsedAsTransferSource);
    g.ds.reset(g.rhi->newRenderBuffer(QRhiRenderBuffer::DepthStencil, QSize(), 1, QRhiRenderBuffer::UsedWithSwapChainOnly));
    g.sc->setDepthStencil(g.ds.get());
    g.rp.reset(g.sc->newCompatibleRenderPassDescriptor()); g.sc->setRenderPassDescriptor(g.rp.get());
    g.ub.reset(g.rhi->newBuffer(QRhiBuffer::Dynamic, QRhiBuffer::UniformBuffer, 80));
    if (!g.ub->create()) return false;
    g.ubc.reset(g.rhi->newBuffer(QRhiBuffer::Dynamic, QRhiBuffer::UniformBuffer, 96));
    if (!g.ubc->create()) return false;
    g.srb.reset(g.rhi->newShaderResourceBindings());
    g.srb->setBindings({QRhiShaderResourceBinding::uniformBuffer(0, QRhiShaderResourceBinding::VertexStage, g.ub.get()),
                        QRhiShaderResourceBinding::uniformBuffer(2, QRhiShaderResourceBinding::FragmentStage, g.ubc.get())});
    if (!g.srb->create()) return false;
    auto sh = [](const unsigned char* b, size_t n) { return QShader::fromSerialized(QByteArray(reinterpret_cast<const char*>(b), qsizetype(n))); };
    QRhiVertexInputLayout lay;
    lay.setBindings({QRhiVertexInputBinding(BYTES_VERTICE)});
    lay.setAttributes({{0, 0, QRhiVertexInputAttribute::Float3, 0}, {0, 1, QRhiVertexInputAttribute::Float3, 12},
                       {0, 2, QRhiVertexInputAttribute::UNormByte4, 24}});
    using P = QRhiGraphicsPipeline;
    auto criar_opaco = [&](std::unique_ptr<P>& p, const unsigned char* vs, size_t vsn, const unsigned char* fs, size_t fsn, bool bias) {
      p.reset(g.rhi->newGraphicsPipeline());
      p->setShaderStages({{QRhiShaderStage::Vertex, sh(vs, vsn)}, {QRhiShaderStage::Fragment, sh(fs, fsn)}});
      p->setVertexInputLayout(lay); p->setShaderResourceBindings(g.srb.get());
      p->setRenderPassDescriptor(g.rp.get());
      p->setDepthTest(true); p->setDepthWrite(true);  // sem descarte de faces de trás, como no viewport Python
      if (bias) { p->setDepthBias(-1); p->setSlopeScaledDepthBias(-1.0f); }
      return p->create();
    };
    if (!criar_opaco(g.pipe, QSB_VERT, QSB_VERT_N, QSB_FRAG, QSB_FRAG_N, false) ||
        !criar_opaco(g.pipe_c, QSB_CVERT, QSB_CVERT_N, QSB_CFRAG, QSB_CFRAG_N, false) ||
        !criar_opaco(g.pipe_tampa, QSB_VERT, QSB_VERT_N, QSB_FRAG, QSB_FRAG_N, true)) return false;
    // N9c: mesmos 3 passes do viewport qrhi (cubo_rhi._criar_pipelines_destaque); só entram no quadro com seleção.
    g.passo_d = (112 + g.rhi->ubufAlignment() - 1) / g.rhi->ubufAlignment() * g.rhi->ubufAlignment();
    g.ubd.reset(g.rhi->newBuffer(QRhiBuffer::Dynamic, QRhiBuffer::UniformBuffer, 9 * g.passo_d));
    if (!g.ubd->create()) return false;
    g.srbd.reset(g.rhi->newShaderResourceBindings());
    g.srbd->setBindings({QRhiShaderResourceBinding::uniformBufferWithDynamicOffset(0, QRhiShaderResourceBinding::VertexStage, g.ubd.get(), 112),
                         QRhiShaderResourceBinding::uniformBuffer(2, QRhiShaderResourceBinding::FragmentStage, g.ubc.get())});
    if (!g.srbd->create()) return false;
    auto criar_destaque = [&](const QShader& vs, const QShader& fs, std::unique_ptr<P>& fill, std::unique_ptr<P>& fill_t, std::unique_ptr<P>* mask, std::unique_ptr<P>* ring, bool bias) {
      auto novo = [&](std::unique_ptr<P>& p, bool prof, std::optional<P::CompareOp> est, bool cor) {
        p.reset(g.rhi->newGraphicsPipeline());
        p->setShaderStages({{QRhiShaderStage::Vertex, vs}, {QRhiShaderStage::Fragment, fs}});
        p->setVertexInputLayout(lay); p->setShaderResourceBindings(g.srbd.get()); p->setRenderPassDescriptor(g.rp.get());
        p->setDepthTest(prof); p->setDepthOp(P::LessOrEqual); p->setDepthWrite(false);  // cai sobre os mesmos pixels do desenho normal
        if (prof && bias) { p->setDepthBias(-1); p->setSlopeScaledDepthBias(-1.0f); }
        if (est) {
          P::StencilOpState op; op.compareOp = *est; op.passOp = *est == P::Always ? P::Replace : P::Keep;
          p->setStencilTest(true); p->setStencilFront(op); p->setStencilBack(op); p->setStencilReadMask(0xFF); p->setStencilWriteMask(0xFF); p->setFlags(P::UsesStencilRef);
        }
        if (!cor) { P::TargetBlend tb; tb.colorWrite = {}; p->setTargetBlends({tb}); }
        return p->create();
      };
      if (!novo(fill, true, std::nullopt, true)) return false;
      if (mask && !novo(*mask, false, P::Always, false)) return false;
      if (ring && !novo(*ring, false, P::NotEqual, true)) return false;
      fill_t.reset(g.rhi->newGraphicsPipeline());
      fill_t->setShaderStages({{QRhiShaderStage::Vertex, vs}, {QRhiShaderStage::Fragment, fs}});
      fill_t->setVertexInputLayout(lay); fill_t->setShaderResourceBindings(g.srbd.get()); fill_t->setRenderPassDescriptor(g.rp.get());
      fill_t->setDepthTest(true); fill_t->setDepthOp(P::LessOrEqual); fill_t->setDepthWrite(false);
      if (bias) { fill_t->setDepthBias(-1); fill_t->setSlopeScaledDepthBias(-1.0f); }
      fill_t->setCullMode(P::Back); fill_t->setFlags(P::UsesBlendConstants);
      P::TargetBlend tb; tb.enable = true;
      tb.srcColor = P::ConstantAlpha; tb.dstColor = P::OneMinusConstantAlpha; tb.opColor = P::Add;
      tb.srcAlpha = P::One; tb.dstAlpha = P::OneMinusConstantAlpha; tb.opAlpha = P::Add;
      fill_t->setTargetBlends({tb});
      return fill_t->create();
    };
    if (!criar_destaque(sh(QSB_DVERT, QSB_DVERT_N), sh(QSB_DFRAG, QSB_DFRAG_N), g.pip_fill, g.pip_fill_t, &g.pip_mask, &g.pip_ring, false) ||
        !criar_destaque(sh(QSB_CDVERT, QSB_CDVERT_N), sh(QSB_CFRAG, QSB_CFRAG_N), g.pip_fill_c, g.pip_fill_t_c, &g.pip_mask_c, &g.pip_ring_c, false) ||
        !criar_destaque(sh(QSB_DVERT, QSB_DVERT_N), sh(QSB_DFRAG, QSB_DFRAG_N), g.pip_fill_tampa, g.pip_fill_t_tampa, nullptr, nullptr, true)) return false;
    g.passo_t = (16 + g.rhi->ubufAlignment() - 1) / g.rhi->ubufAlignment() * g.rhi->ubufAlignment();
    g.ubt.reset(g.rhi->newBuffer(QRhiBuffer::Dynamic, QRhiBuffer::UniformBuffer, quint32(256 * g.passo_t)));
    if (!g.ubt->create()) return false;
    g.srbt.reset(g.rhi->newShaderResourceBindings());
    g.srbt->setBindings({QRhiShaderResourceBinding::uniformBuffer(0, QRhiShaderResourceBinding::VertexStage, g.ub.get()),
                         QRhiShaderResourceBinding::uniformBufferWithDynamicOffset(1, QRhiShaderResourceBinding::FragmentStage, g.ubt.get(), 16),
                         QRhiShaderResourceBinding::uniformBuffer(2, QRhiShaderResourceBinding::FragmentStage, g.ubc.get())});
    if (!g.srbt->create()) return false;
    auto criar_transp = [&](std::unique_ptr<P>& p, const unsigned char* vs, size_t vsn, const unsigned char* fs, size_t fsn, bool bias) {
      p.reset(g.rhi->newGraphicsPipeline());
      p->setShaderStages({{QRhiShaderStage::Vertex, sh(vs, vsn)}, {QRhiShaderStage::Fragment, sh(fs, fsn)}});
      p->setVertexInputLayout(lay); p->setShaderResourceBindings(g.srbt.get()); p->setRenderPassDescriptor(g.rp.get());
      p->setDepthTest(true); p->setDepthWrite(false); p->setCullMode(P::Back);  // CullMode Back: triangulos de orientacao negativa deixam buracos; decisao do PO pendente (lote Opus 87 item 5)
      if (bias) { p->setDepthBias(-1); p->setSlopeScaledDepthBias(-1.0f); }
      P::TargetBlend tb; tb.enable = true;
      tb.srcColor = P::SrcAlpha; tb.dstColor = P::OneMinusSrcAlpha; tb.opColor = P::Add;
      tb.srcAlpha = P::One; tb.dstAlpha = P::OneMinusConstantAlpha; tb.opAlpha = P::Add;
      p->setTargetBlends({tb});
      return p->create();
    };
    if (!criar_transp(g.pipe_t, QSB_VERT, QSB_VERT_N, QSB_TFRAG, QSB_TFRAG_N, false) ||
        !criar_transp(g.pipe_t_c, QSB_CVERT, QSB_CVERT_N, QSB_CTFRAG, QSB_CTFRAG_N, false) ||
        !criar_transp(g.pipe_tampa_t, QSB_VERT, QSB_VERT_N, QSB_TFRAG, QSB_TFRAG_N, true)) return false;
    QRhiVertexInputLayout lay_l;
    lay_l.setBindings({QRhiVertexInputBinding(24)});
    lay_l.setAttributes({{0, 0, QRhiVertexInputAttribute::Float3, 0}, {0, 1, QRhiVertexInputAttribute::Float3, 12}});
    g.pipe_l.reset(g.rhi->newGraphicsPipeline());
    g.pipe_l->setShaderStages({{QRhiShaderStage::Vertex, sh(QSB_LVERT, QSB_LVERT_N)}, {QRhiShaderStage::Fragment, sh(QSB_LFRAG, QSB_LFRAG_N)}});
    g.pipe_l->setTopology(P::Lines); g.pipe_l->setLineWidth(1.0f);
    g.pipe_l->setVertexInputLayout(lay_l); g.pipe_l->setShaderResourceBindings(g.srb.get()); g.pipe_l->setRenderPassDescriptor(g.rp.get());
    g.pipe_l->setDepthTest(false); g.pipe_l->setDepthWrite(false); g.pipe_l->setCullMode(P::None);
    if (!g.pipe_l->create()) return false;
    ++contextos; tri_placa = 0; seq_placa_ = 0;
    return true;
  }
  // T30b2: compara o instantâneo da cena com a placa, por posição. Lote novo (posição além da placa) e sub-lote trocado (mesma posição, ponteiro diferente) são
  // reenviados; os demais não. Fila: novos antes dos trocados. Sem trocado no plano, cada novo entra ao completar (prefixo contínuo, como antes). Com trocado, o
  // lote novo e os trocados entram JUNTOS, no quadro em que o último completa, e só então a sequência da placa avança (nunca duas paredes nem nenhuma).
  void enviar(Gpu& g, QRhiResourceUpdateBatch* rub, size_t& gasto, Rel::time_point t0) {  // orçamento por quadro; sempre da cópia compacta; só lotes COMPLETOS entram no desenho
    const Instantaneo s = cena_.instantaneo();  // uma chamada só, sem segurar Motor::m_ (ordem Motor::m_ → DadosCena::m_ → mc_ intocada)
    g.cena_ger = s.ger; g.cena_ver = s.ver;
    if (s.ger != g.ger || s.lotes.size() < g.pos.size()) {  // limpar() (ou perda de contexto): a placa volta a zero e tudo é reenviado
      g.pos.clear(); g.prontos.clear(); g.pend = {}; g.ger = s.ger; tri_placa = 0; seq_placa_ = 0;
      g.tampa = {}; g.pend_tampa = {}; g.tampa_ok = false; g.tampa_envio_pendente = false; ++g.tampa_seq; g.tampa_opacas.clear(); g.tampa_transp.clear(); g.tampa_sel.clear(); g.tampa_sel_tem_opaca = false; g.tampa_sel_tem_transp = false; tampa_versao_placa_ = 0;
    }
    const size_t n = s.lotes.size();
    auto vigente = [&](size_t q, const auto& d) { return q < n && s.lotes[q] == d; };  // falso = troca repetida: a versão preparada ficou velha
    for (auto it = g.prontos.begin(); it != g.prontos.end();) it = vigente(it->first, it->second.d) ? std::next(it) : g.prontos.erase(it);
    if (g.pend.d && !vigente(g.pend.pos, g.pend.d)) g.pend = {};
    std::vector<size_t> fila; bool trocado = false;  // novos primeiro, depois os trocados
    auto falta = [&](size_t p) { return !g.prontos.count(p) && !(g.pend.d && g.pend.pos == p); };
    for (size_t p = g.pos.size(); p < n; ++p) if (falta(p)) fila.push_back(p);
    for (size_t p = 0; p < g.pos.size(); ++p) if (s.lotes[p] != g.pos[p].d) { trocado = true; if (falta(p)) fila.push_back(p); }
    auto prox = fila.begin();
    while (gasto < ORCAMENTO_BYTES && Rel::now() - t0 < ORCAMENTO_TEMPO) {
      Pend& p = g.pend;
      if (!p.d) {
        if (prox == fila.end()) break;
        const size_t q = *prox++; const auto& d = s.lotes[q];
        if (d->i.empty()) { g.prontos[q] = {d, {}}; continue; }  // lote sem triângulos: já "na placa"
        p.pos = q; p.voff = p.ioff = 0; p.e.n = quint32(d->i.size());
        p.e.vb.reset(g.rhi->newBuffer(QRhiBuffer::Immutable, QRhiBuffer::VertexBuffer, quint32(d->v.size())));
        p.e.ib.reset(g.rhi->newBuffer(QRhiBuffer::Immutable, QRhiBuffer::IndexBuffer, quint32(d->i.size() * 4)));
        if (!p.e.vb->create() || !p.e.ib->create()) {  // achado 5: o lote NÃO se perde; continua pendente e repete no quadro seguinte
          --prox; p = {}; { std::lock_guard<std::mutex> l(m_); info_ = "AVISO: create() de buffer falhou; repetindo no quadro seguinte"; } break;
        }
        p.d = d;
      }
      const bool vert = p.voff < p.d->v.size();  // primeiro os vértices, depois os índices
      const size_t total = vert ? p.d->v.size() : p.d->i.size() * 4, off = vert ? p.voff : p.ioff, un = vert ? BYTES_VERTICE : 4;
      const size_t m = (std::min)(total - off, (ORCAMENTO_BYTES - gasto) / un * un);  // fatia em múltiplo de `un`: o quadro nunca passa de ORCAMENTO_BYTES
      if (!m) break;
      const unsigned char* dados = vert ? p.d->v.data() : reinterpret_cast<const unsigned char*>(p.d->i.data());
      rub->uploadStaticBuffer(vert ? p.e.vb.get() : p.e.ib.get(), quint32(off), quint32(m), dados + off);
      (vert ? p.voff : p.ioff) += m; gasto += m; ++fatias_;
      if (p.voff == p.d->v.size() && p.ioff == p.d->i.size() * 4) { g.prontos[p.pos] = {std::move(p.d), std::move(p.e)}; p = {}; }  // completo, ainda fora do desenho
    }
    // Entrada: sem trocado, o prefixo contínuo de novos prontos; com trocado, tudo de uma vez e só quando nada falta.
    const bool tudo = trocado && prox == fila.end() && !g.pend.d;
    auto entrar = [&](Slot&& sl, size_t q) {
      const int novo = int(sl.d->i.size() / 3);
      if (q == g.pos.size()) { tri_placa += novo; g.pos.push_back(std::move(sl)); }
      else { tri_placa += novo - int(g.pos[q].d->i.size() / 3); g.pos[q] = std::move(sl); }
      seq_placa_ = (std::max)(seq_placa_, g.pos.back().d->seq);  // sequência = a do último lote que a placa tem por inteiro
    };
    if (tudo) { for (auto& [q, sl] : g.prontos) entrar(std::move(sl), q); g.prontos.clear(); }
    else if (!trocado) {
      for (auto it = g.prontos.find(g.pos.size()); it != g.prontos.end(); it = g.prontos.find(g.pos.size())) { entrar(std::move(it->second), it->first); g.prontos.erase(it); }
    }
    g.envio_pendente = prox != fila.end() || g.pend.d != nullptr || !g.prontos.empty();
  }
  void enviar_tampa(Gpu& g, QRhiResourceUpdateBatch* rub, size_t& gasto, Rel::time_point t0, const ChaveTampa& chave_atual) {
    g.tampa_envio_pendente = false;
    ResultadoTampaMotor res;
    {
      std::lock_guard<std::mutex> l(et_->mt);
      if (!et_->resultado.valido || et_->resultado.cortev != chave_atual.cortev) return;
      res = et_->resultado;
    }
    if (g.tampa_ok && g.tampa.chave == res.chave) {
      g.pend_tampa = {};
      tampa_versao_placa_ = (res.chave == chave_atual) ? res.cortev : 0;
      return;
    }
    if (!g.pend_tampa.ativa || g.pend_tampa.chave != res.chave) {
      g.pend_tampa = {};
      g.pend_tampa.ativa = true;
      g.pend_tampa.chave = res.chave;
      g.pend_tampa.objs.resize(res.lotes.size());
      size_t nv = 0, ni = 0;
      for (const auto& dl : res.lotes) if (dl) { nv += dl->vertices.size(); ni += dl->indices.size(); }
      g.pend_tampa.v.reserve(nv);
      g.pend_tampa.i.reserve(ni);
      for (size_t idx = 0; idx < res.lotes.size(); ++idx) {
        const auto& dl = res.lotes[idx];
        if (!dl || dl->indices.empty()) continue;
        const uint32_t bv = uint32_t(g.pend_tampa.v.size()), bi = uint32_t(g.pend_tampa.i.size());
        g.pend_tampa.v.insert(g.pend_tampa.v.end(), dl->vertices.begin(), dl->vertices.end());
        for (uint32_t x : dl->indices) g.pend_tampa.i.push_back(bv + x);
        for (const auto& f : dl->objs) g.pend_tampa.objs[idx].push_back({f.guid, bi + f.pi, f.ni});
      }
      if (g.pend_tampa.i.empty()) {
        g.tampa.vb.reset(); g.tampa.ib.reset(); g.tampa.n = 0;
        g.tampa.chave = std::move(g.pend_tampa.chave); g.tampa.objs = std::move(g.pend_tampa.objs);
        g.tampa_ok = true; ++g.tampa_seq; g.pend_tampa = {};
        tampa_versao_placa_ = (g.tampa.chave == chave_atual) ? g.tampa.chave.cortev : 0;
        return;
      }
      g.pend_tampa.n = quint32(g.pend_tampa.i.size());
      g.pend_tampa.vb.reset(g.rhi->newBuffer(QRhiBuffer::Immutable, QRhiBuffer::VertexBuffer, quint32(g.pend_tampa.v.size() * sizeof(VerticeTampa))));
      g.pend_tampa.ib.reset(g.rhi->newBuffer(QRhiBuffer::Immutable, QRhiBuffer::IndexBuffer, quint32(g.pend_tampa.i.size() * 4)));
      if (!g.pend_tampa.vb->create() || !g.pend_tampa.ib->create()) {
        g.pend_tampa = {};
        g.tampa_envio_pendente = true;
        { std::lock_guard<std::mutex> l(m_); info_ = "AVISO: create() de buffer da tampa falhou; repetindo no quadro seguinte"; }
        return;
      }
    }
    auto& p = g.pend_tampa;
    const size_t vb_total = p.v.size() * sizeof(VerticeTampa), ib_total = p.i.size() * 4;
    while (gasto < ORCAMENTO_BYTES && Rel::now() - t0 < ORCAMENTO_TEMPO && (p.voff < vb_total || p.ioff < ib_total)) {
      const bool vert = p.voff < vb_total;
      const size_t total = vert ? vb_total : ib_total, off = vert ? p.voff : p.ioff, un = vert ? sizeof(VerticeTampa) : 4;
      const size_t m = (std::min)(total - off, (ORCAMENTO_BYTES - gasto) / un * un);
      if (!m) break;
      const unsigned char* dados = vert ? reinterpret_cast<const unsigned char*>(p.v.data()) : reinterpret_cast<const unsigned char*>(p.i.data());
      rub->uploadStaticBuffer(vert ? p.vb.get() : p.ib.get(), quint32(off), quint32(m), dados + off);
      (vert ? p.voff : p.ioff) += m; gasto += m; ++fatias_;
    }
    if (p.voff == vb_total && p.ioff == ib_total) {
      g.tampa.vb = std::move(p.vb); g.tampa.ib = std::move(p.ib); g.tampa.n = p.n;
      g.tampa.chave = std::move(p.chave); g.tampa.objs = std::move(p.objs);
      g.tampa_ok = true; ++g.tampa_seq; p = {};
      tampa_versao_placa_ = (g.tampa.chave == chave_atual) ? g.tampa.chave.cortev : 0;
    } else {
      g.tampa_envio_pendente = true;
    }
  }
  enum class Fim { Parar, Perdido };
  Fim quadros(Gpu& g) {
    tampa_versao_placa_ = 0;
    auto prox = Rel::now();
    bool dormiu = true;
    std::unique_ptr<QRhiReadbackResult> rb;  // captura em andamento (o resultado chega depois do fim do quadro)
    while (!parar_) {
      const bool sob_demanda = sob_demanda_.load();
      if (!sob_demanda) {
        prox += std::chrono::milliseconds(16);
        const auto now = Rel::now();
        if (prox < now) prox = now;  // sem rajada para recuperar quadros atrasados
        std::unique_lock<std::mutex> l(m_acorda_);
        cv_acorda_.wait_until(l, prox, [&] { return parar_.load(); });
        if (parar_) break;
      }
      if (perdida_) {  // soltura estourou 3 s: a swapchain nunca mais é tocada (nem createOrResize); com a superfície de volta, `laco` a abandona e recria a QRhi (achado 6)
        rb.reset(); soltar = false;
        if (exposta) return Fim::Perdido;
        if (sob_demanda) {
          std::unique_lock<std::mutex> l(m_acorda_);
          cv_acorda_.wait(l, [&] { return parar_.load() || exposta.load() || perder.load(); });
          dormiu = true;
        }
        continue;
      }
      if (soltar) {  // a superfície vai ser destruída: libera a swapchain NESTA thread e confirma
        g.pronta = false; g.sc->destroy(); rb.reset(); g.rb_pendente = false; ++superficies_soltas;
        if (gl_) g.rhi->makeThreadLocalNativeContextCurrent();  // GL: o contexto não fica atual numa janela prestes a ser destruída
        { std::lock_guard<std::mutex> l(m_); solto_ = true; soltar = false; cv_.notify_all(); }
        dormiu = true;
        continue;
      }
      if (perder) { perder = false; return Fim::Perdido; }
      if (!exposta) {
        prox = Rel::now();
        if (sob_demanda) {
          std::unique_lock<std::mutex> l(m_acorda_);
          cv_acorda_.wait(l, [&] { return parar_.load() || exposta.load() || soltar.load() || perder.load(); });
          dormiu = true;
        }
        continue;
      }
      // O que vale é o tamanho REAL do backbuffer; refaz a swapchain quando ele diverge do tamanho atual da superfície (padrão do QRhi).
      uint64_t pedido_antes = 0;
      if (sob_demanda) { std::lock_guard<std::mutex> l(m_acorda_); pedido_antes = pedido_; }
      if (g.sc->surfacePixelSize().isEmpty()) {
        prox = Rel::now();
        if (sob_demanda) {
          std::unique_lock<std::mutex> l(m_acorda_);
          if (pedido_ == pedido_antes && !parar_ && exposta && !soltar && !perder) {
            cv_acorda_.wait_for(l, std::chrono::milliseconds(250), [&] {
              return parar_.load() || !exposta.load() || soltar.load() || perder.load() || pedido_ != pedido_antes;
            });
          }
          dormiu = true;
        }
        continue;
      }
      const uint64_t ev = expose_v_.load();
      if (sob_demanda) {
        bool cap_pedida = false;
        { std::lock_guard<std::mutex> l(m_); cap_pedida = cap_pedida_; }
        const auto cv = cena_.versao();
        const auto ec = cam_.estado();
        uint64_t sv, ov, tv, cv_corte, tpv, lv, ev_est;
        bool ta = false; Rel::time_point tc_mudou{};
        {
          std::lock_guard<std::mutex> l(ms_);
          sv = selv_; ov = ocultosv_; tv = transpv_; cv_corte = cortev_; tpv = tampav_;
          ta = tampa_ativa_; tc_mudou = t_corte_mudou_; lv = linhasv_; ev_est = estilov_;
        }
        bool precisa_desenhar =
            !g.pronta || g.sc->currentPixelSize() != g.sc->surfacePixelSize() || g.frame_retry || g.rb_pendente || cap_pedida ||
            ev != g.expose_v ||
            cv.first != g.cena_ger || cv.second != g.cena_ver || g.envio_pendente ||
            ec.ver != g.cam_v || ec.pendente || ec.animando ||
            sv != g.sel_v || ov != g.oc_v || tv != g.tr_v || cv_corte != g.corte_v || tpv != g.tampa_v || lv != g.lv_ || ev_est != g.estilo_v ||
            g.tampa_envio_pendente;
        auto espera_max = std::chrono::milliseconds(250);
        if (ta) {
          const bool tampa_pos_igual =
              g.pos.size() == g.tampa_chave_pedida.pos.size() &&
              std::equal(g.pos.begin(), g.pos.end(), g.tampa_chave_pedida.pos.begin(),
                         [](const Slot& a, const std::shared_ptr<Dados>& b) { return a.d.get() == b.get(); });
          if (!g.tampa_ativa || tpv != g.tampav_pedida || cv_corte != g.tampa_chave_pedida.cortev || !tampa_pos_igual) {
            const auto decorrido = Rel::now() - tc_mudou;
            if (decorrido >= std::chrono::milliseconds(200)) precisa_desenhar = true;
            else {
              const auto faltam = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::milliseconds(200) - decorrido) + std::chrono::milliseconds(1);
              if (faltam < espera_max) espera_max = faltam;
            }
          }
          if (!precisa_desenhar) {
            std::lock_guard<std::mutex> lt(et_->mt);
            if (et_->resultado.valido && et_->resultado.cortev == cv_corte && (!g.tampa_ok || g.tampa.chave != et_->resultado.chave))
              precisa_desenhar = true;
          }
        }
        if (!precisa_desenhar) {
          std::unique_lock<std::mutex> l(m_acorda_);
          if (pedido_ == pedido_antes && !parar_ && exposta && !soltar && !perder) {
            cv_acorda_.wait_for(l, espera_max, [&] {
              return parar_.load() || !exposta.load() || soltar.load() || perder.load() || pedido_ != pedido_antes;
            });
          }
          dormiu = true;
          continue;
        }
        if (dormiu) {
          prox = Rel::now();
          dormiu = false;
        } else {
          prox += std::chrono::milliseconds(16);
          const auto now = Rel::now();
          if (prox < now) prox = now;
          std::unique_lock<std::mutex> l(m_acorda_);
          cv_acorda_.wait_until(l, prox, [&] { return parar_.load() || !exposta.load() || soltar.load() || perder.load(); });
          if (parar_) break;
          if (!exposta || soltar || perder) { dormiu = true; continue; }
        }
      }
      if (!g.pronta || g.sc->currentPixelSize() != g.sc->surfacePixelSize()) { g.pronta = g.sc->createOrResize(); if (!g.pronta) { g.frame_retry = true; continue; } }
      auto r = g.rhi->beginFrame(g.sc.get());
      if (r == QRhi::FrameOpSwapChainOutOfDate) { g.pronta = g.sc->createOrResize(); g.frame_retry = true; continue; }
      if (r == QRhi::FrameOpDeviceLost) return Fim::Perdido;
      if (r != QRhi::FrameOpSuccess) { g.frame_retry = true; continue; }
      g.frame_retry = false;
      g.expose_v = ev;
      QRhiResourceUpdateBatch* rub = g.rhi->nextResourceUpdateBatch();
      size_t gasto = 0; const auto t0 = Rel::now();
      enviar(g, rub, gasto, t0);
      float cd[3], cc[3]; int esp; std::array<float, 24> planos{}; int nplanos = 0;
      uint64_t cortev = 0, tampav = 0; bool tampa_ativa = false; Rel::time_point t_corte_mudou{};
      std::vector<std::shared_ptr<Dados>> pos_tampa;
      {  // a varredura dos objetos só roda quando a seleção, os ocultos ou o que está na placa mudou
        std::lock_guard<std::mutex> l(ms_); esp = esp_; std::copy(cd_, cd_ + 3, cd); std::copy(cc_, cc_ + 3, cc); planos = planos_; nplanos = nplanos_;
        cortev = cortev_; tampav = tampav_; tampa_ativa = tampa_ativa_; t_corte_mudou = t_corte_mudou_;
        g.corte_v = cortev_; g.tampa_v = tampav_; g.estilo_v = estilov_;
        std::vector<const Dados*> pos;
        pos.reserve(g.pos.size()); pos_tampa.reserve(g.pos.size());
        for (auto& sl : g.pos) { pos.push_back(sl.d.get()); pos_tampa.push_back(sl.d); }
        const bool sem_oc = ocultos_.empty() && transparentes_.empty();
        if (ocultosv_ != g.oc_v || transpv_ != g.oc_tv || pos != g.oc_pos || sem_oc != !g.tem_ocultos) {
          g.oc_v = ocultosv_; g.oc_tv = transpv_; g.oc_pos = pos; g.tem_ocultos = !sem_oc; g.docultos.clear();
          if (g.tem_ocultos) {
            g.docultos.resize(g.pos.size());
            for (size_t idx = 0; idx < g.pos.size(); ++idx) {
              auto& sl = g.pos[idx]; if (!sl.e.n) continue;
              std::vector<Gpu::Faixa> excl;
              for (auto& o : sl.d->objs) if (o.ni && (ocultos_.count(o.guid) || transparentes_.count(o.guid))) excl.push_back({o.pi, o.ni});
              auto& out = g.docultos[idx];
              if (excl.empty()) { out.push_back({0, sl.e.n}); continue; }
              std::sort(excl.begin(), excl.end(), [](const Gpu::Faixa& a, const Gpu::Faixa& b) { return a.pi < b.pi; });
              uint32_t cur = 0;
              for (const auto& f : excl) {
                if (f.pi > cur) out.push_back({cur, f.pi - cur});
                cur = (std::max)(cur, f.pi + f.ni);
              }
              if (cur < sl.e.n) out.push_back({cur, sl.e.n - cur});
            }
          }
        }
        const bool sem_tr = transparentes_.empty();
        const bool com_esp = esp > 0;
        if (transpv_ != g.tr_v || ocultosv_ != g.tr_oc_v || selv_ != g.tr_sel_v || pos != g.tr_pos || sem_tr != g.tr_vazia || com_esp != g.tr_com_esp) {
          g.tr_v = transpv_; g.tr_oc_v = ocultosv_; g.tr_sel_v = selv_; g.tr_pos = pos; g.tr_vazia = sem_tr; g.tr_com_esp = com_esp;
          g.dtransp.clear(); g.alfas_t.clear();
          if (!sem_tr) {
            for (auto& sl : g.pos) if (sl.e.n) for (auto& o : sl.d->objs) {
              if (!o.ni || ocultos_.count(o.guid) || (com_esp && sel_.count(o.guid))) continue;
              auto it = transparentes_.find(o.guid);
              if (it == transparentes_.end()) continue;
              uint32_t slot = 0;
              while (slot < g.alfas_t.size() && g.alfas_t[slot] != it->second) ++slot;
              if (slot == g.alfas_t.size()) g.alfas_t.push_back(it->second);
              g.dtransp.push_back({&sl.e, o.pi, o.ni, slot});
            }
          }
        }
        if (selv_ != g.sel_v || ocultosv_ != g.sel_oc_v || transpv_ != g.sel_tr_v || pos != g.sel_pos || (sel_.empty() || esp <= 0) != g.sel_vazia) {
          g.sel_v = selv_; g.sel_oc_v = ocultosv_; g.sel_tr_v = transpv_; g.sel_pos = std::move(pos); g.sel_vazia = sel_.empty() || esp <= 0;
          g.dsel.clear(); g.sel_tem_opaca = false; g.sel_tem_transp = false;
          if (!g.sel_vazia) for (auto& sl : g.pos) if (sl.e.n) for (auto& o : sl.d->objs)
            if (o.ni && sel_.count(o.guid) && !ocultos_.count(o.guid)) {
              auto it = transparentes_.find(o.guid);
              const float alfa = it != transparentes_.end() ? it->second : 1.0f;
              if (alfa < 1.0f) g.sel_tem_transp = true; else g.sel_tem_opaca = true;
              g.dsel.push_back({&sl.e, o.pi, o.ni, alfa});
            }
        }
        if (linhasv_ != g.lv_) {
          g.lv_ = linhasv_; g.nl_ = quint32(linhas_.size() / 6); g.vbl.reset();
          if (g.nl_ > 0) {
            const quint32 bytes = quint32(linhas_.size() * sizeof(float));
            g.vbl.reset(g.rhi->newBuffer(QRhiBuffer::Immutable, QRhiBuffer::VertexBuffer, bytes));
            if (g.vbl->create()) rub->uploadStaticBuffer(g.vbl.get(), 0, bytes, linhas_.data());
            else { g.vbl.reset(); g.nl_ = 0; g.lv_ = ~0ull; }
          }
        }
      }
      if (!tampa_ativa) {
        if (g.tampa_ativa || g.tampa_ok || g.pend_tampa.ativa) {
          g.tampa_ativa = false; g.tampa_chave_pedida = {};
          g.tampa = {}; g.pend_tampa = {}; g.tampa_ok = false; ++g.tampa_seq; g.tampa_opacas.clear(); g.tampa_transp.clear(); g.tampa_sel.clear(); g.tampa_sel_tem_opaca = false; g.tampa_sel_tem_transp = false;
          tampa_versao_placa_ = 0;
          ++et_->seq_enviada;
          std::lock_guard<std::mutex> lt(et_->mt);
          et_->tem_pedido = false; et_->resultado.valido = false;
        }
      } else {
        if (cortev != g.tampa_cortev_visto) {
          g.tampa_cortev_visto = cortev;
          g.pend_tampa = {};
          tampa_versao_placa_ = 0;
          ++et_->seq_enviada;
          std::lock_guard<std::mutex> lt(et_->mt);
          et_->tem_pedido = false;
        }
        ChaveTampa chave_atual{cortev, std::move(pos_tampa)};
        const bool mudou = !g.tampa_ativa || tampav != g.tampav_pedida || chave_atual != g.tampa_chave_pedida;
        if (mudou && Rel::now() - t_corte_mudou >= std::chrono::milliseconds(200)) {
          std::vector<std::array<double, 4>> ps;
          ps.reserve(size_t(nplanos));
          for (int i = 0; i < nplanos; ++i) {
            const size_t k = size_t(i) * 4;
            ps.push_back({planos[k], planos[k + 1], planos[k + 2], planos[k + 3]});
          }
          pedir_tampa(chave_atual, std::move(ps));
          g.tampa_chave_pedida = chave_atual;
          g.tampav_pedida = tampav;
          g.tampa_ativa = true;
        }
        enviar_tampa(g, rub, gasto, t0, chave_atual);
        if (g.tampa_ok && g.tampa.chave.cortev == cortev && g.tampa.n > 0) {
          if (g.tampa_seq != g.tampa_cache_seq || g.tampa_oc_v != g.oc_v || g.tampa_tr_v != g.oc_tv ||
              g.tampa_sel_v != g.sel_v || g.tampa_com_esp != g.tr_com_esp || g.tampa_oc_pos != g.oc_pos) {
            std::lock_guard<std::mutex> l(ms_);
            g.tampa_cache_seq = g.tampa_seq; g.tampa_oc_v = g.oc_v; g.tampa_tr_v = g.oc_tv;
            g.tampa_sel_v = g.sel_v; g.tampa_com_esp = g.tr_com_esp; g.tampa_oc_pos = g.oc_pos;
            g.tampa_opacas.clear(); g.tampa_transp.clear(); g.tampa_sel.clear();
            g.tampa_sel_tem_opaca = false; g.tampa_sel_tem_transp = false;
            const bool com_esp = esp > 0;
            const size_t nl = (std::min)(g.pos.size(), g.tampa.chave.pos.size());
            for (size_t idx = 0; idx < nl; ++idx) {
              if (g.pos[idx].d.get() != g.tampa.chave.pos[idx].get()) continue;
              for (const FaixaTampa& f : g.tampa.objs[idx]) {
                if (!f.ni || ocultos_.count(f.guid)) continue;
                const auto it_tr = transparentes_.find(f.guid);
                const bool eh_tr = it_tr != transparentes_.end();
                if (com_esp && sel_.count(f.guid)) {
                  const float alfa = eh_tr ? it_tr->second : 1.0f;
                  if (alfa < 1.0f) g.tampa_sel_tem_transp = true; else g.tampa_sel_tem_opaca = true;
                  g.tampa_sel.push_back({f.pi, f.ni, alfa});
                } else if (eh_tr) {
                  uint32_t slot = 0;
                  while (slot < g.alfas_t.size() && g.alfas_t[slot] != it_tr->second) ++slot;
                  if (slot == g.alfas_t.size()) g.alfas_t.push_back(it_tr->second);
                  g.tampa_transp.push_back({f.pi, f.ni, slot});
                } else {
                  if (!g.tampa_opacas.empty() && g.tampa_opacas.back().pi + g.tampa_opacas.back().ni == f.pi)
                    g.tampa_opacas.back().ni += f.ni;
                  else g.tampa_opacas.push_back({f.pi, f.ni});
                }
              }
            }
          }
        }
      }
      const std::vector<Gpu::Sel>& dsel = g.dsel;
      bool pedida; double bmin[3], bmax[3];
      { std::lock_guard<std::mutex> l(m_); pedida = cap_pedida_; }
      const bool com_caixa = cena_.caixa(bmin, bmax);
      bool corte_ativo = false;
      if (nplanos > 0 && com_caixa) {
        for (int p = 0; p < nplanos && !corte_ativo; ++p) {
          const float* pl = planos.data() + size_t(p) * 4;
          for (int c = 0; c < 8; ++c) {
            const float x = float(c & 1 ? bmax[0] : bmin[0]);
            const float y = float(c & 2 ? bmax[1] : bmin[1]);
            const float z = float(c & 4 ? bmax[2] : bmin[2]);
            if (pl[0] * x + pl[1] * y + pl[2] * z + pl[3] < 0.0f) { corte_ativo = true; break; }
          }
        }
      }
      const QSize alvo = g.sc->currentPixelSize();  // tamanho real do backbuffer
      const auto ec = cam_.estado();
      g.cam_v = ec.ver;
      const Camera c = cam_.aplicar(alvo.height(), double(alvo.width()) / (std::max)(alvo.height(), 1), com_caixa ? bmin : nullptr, com_caixa ? bmax : nullptr);
      if (!pedida) rb.reset();  // `capturar` desistiu: descarta a leitura pendente
      const double az = c.azimute * 3.14159265358979323846 / 180, el = c.elevacao * 3.14159265358979323846 / 180;
      const QVector3D alvo3(float(c.alvo[0]), float(c.alvo[1]), float(c.alvo[2]));
      const QVector3D pos = alvo3 + float(c.distancia) * QVector3D(float(std::cos(el) * std::cos(az)), float(std::cos(el) * std::sin(az)), float(std::sin(el)));
      double longe = 20000, perto = 0.05;
      if (com_caixa) {  // perto/longe pela caixa da cena a cada quadro (como no viewport Python)
        const QVector3D centro(float(bmin[0] + bmax[0]) / 2, float(bmin[1] + bmax[1]) / 2, float(bmin[2] + bmax[2]) / 2);
        const double raio = std::sqrt(std::pow(bmax[0] - bmin[0], 2) + std::pow(bmax[1] - bmin[1], 2) + std::pow(bmax[2] - bmin[2], 2)) / 2;
        longe = ((pos - centro).length() + raio) * 1.1; perto = (std::max)(longe / 10000.0, 0.05);
      }
      QMatrix4x4 proj, vista;
      proj.perspective(45.0f, float(alvo.width()) / float(alvo.height()), float(perto), float(longe));
      vista.lookAt(pos, alvo3, QVector3D(0, 0, 1));
      const QMatrix4x4 mvp = g.rhi->clipSpaceCorrMatrix() * proj * vista;
      const QVector3D frente = (alvo3 - pos).normalized();
      const float luz[4] = {frente.x(), frente.y(), frente.z(), 0.0f};
      rub->updateDynamicBuffer(g.ub.get(), 0, 64, mvp.constData());
      rub->updateDynamicBuffer(g.ub.get(), 64, 16, luz);
      if (corte_ativo) {
        std::array<float, 24> ubc{};
        for (int i = 0; i < 6; ++i) {
          if (i < nplanos) std::copy_n(planos.data() + size_t(i) * 4, 4, ubc.data() + size_t(i) * 4);
          else ubc[size_t(i) * 4 + 3] = 1.0f;  // plano inativo: (0, 0, 0, 1) sempre mantém
        }
        rub->updateDynamicBuffer(g.ubc.get(), 0, 96, ubc.data());
      }
      const bool desenha_tampa = corte_ativo && tampa_ativa && g.tampa_ok && g.tampa.chave.cortev == cortev && g.tampa.n > 0;
      if (!dsel.empty() || (desenha_tampa && !g.tampa_sel.empty())) {  // bloco 0 = preenchimento; 1..8 = contorno nas 8 direções, `esp` pixels FÍSICOS de afastamento
        std::vector<float> bl(size_t(9 * g.passo_d / 4), 0.0f);
        const float ex = 2.0f * esp / (std::max)(alvo.width(), 1), ey = 2.0f * esp / (std::max)(alvo.height(), 1);
        static const int dir[8][2] = {{1, 0}, {-1, 0}, {0, 1}, {0, -1}, {1, 1}, {-1, 1}, {1, -1}, {-1, -1}};
        for (int b = 0; b < 9; ++b) {
          float* p = bl.data() + size_t(b * g.passo_d / 4);
          std::copy(mvp.constData(), mvp.constData() + 16, p); std::copy(luz, luz + 4, p + 16);
          std::copy(b ? cc : cd, (b ? cc : cd) + 3, p + 20); p[23] = b ? 1.0f : 0.0f;  // a = 1 pinta chapado (contorno), a = 0 sombreia (preenchimento)
          if (b) { p[24] = ex * dir[b - 1][0]; p[25] = ey * dir[b - 1][1]; }
        }
        rub->updateDynamicBuffer(g.ubd.get(), 0, quint32(bl.size() * 4), bl.data());
      }
      if (!g.alfas_t.empty()) {
        std::vector<float> bt(g.alfas_t.size() * size_t(g.passo_t / 4), 0.0f);
        for (size_t k = 0; k < g.alfas_t.size(); ++k) bt[k * size_t(g.passo_t / 4)] = g.alfas_t[k];
        rub->updateDynamicBuffer(g.ubt.get(), 0, quint32(bt.size() * 4), bt.data());
      }
      QRhiCommandBuffer* cb = g.sc->currentFrameCommandBuffer();
      cb->beginPass(g.sc->currentFrameRenderTarget(), QColor(30, 30, 40), {1.0f, 0}, rub);
      cb->setGraphicsPipeline(corte_ativo ? g.pipe_c.get() : g.pipe.get());
      cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
      cb->setShaderResources();
      for (size_t idx = 0; idx < g.pos.size(); ++idx) {
        auto& e = g.pos[idx].e; if (!e.n) continue;
        if (g.tem_ocultos && g.docultos[idx].empty()) continue;
        const QRhiCommandBuffer::VertexInput vi(e.vb.get(), 0);
        cb->setVertexInput(0, 1, &vi, e.ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
        if (!g.tem_ocultos) cb->drawIndexed(e.n);
        else for (const Gpu::Faixa& f : g.docultos[idx]) cb->drawIndexed(f.ni, 1, f.pi, 0, 0);
      }
      if (desenha_tampa && !g.tampa_opacas.empty()) {
        cb->setGraphicsPipeline(g.pipe_tampa.get());
        cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
        cb->setShaderResources();
        const QRhiCommandBuffer::VertexInput vi(g.tampa.vb.get(), 0);
        cb->setVertexInput(0, 1, &vi, g.tampa.ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
        for (const Gpu::Faixa& f : g.tampa_opacas) cb->drawIndexed(f.ni, 1, f.pi, 0, 0);
      }
      if (!g.dtransp.empty()) {
        cb->setGraphicsPipeline(corte_ativo ? g.pipe_t_c.get() : g.pipe_t.get());
        cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
        for (const Gpu::Transp& t : g.dtransp) {
          const QRhiCommandBuffer::DynamicOffset off(1, quint32(t.slot * g.passo_t));
          cb->setShaderResources(g.srbt.get(), 1, &off);
          const QRhiCommandBuffer::VertexInput vi(t.e->vb.get(), 0);
          cb->setVertexInput(0, 1, &vi, t.e->ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
          cb->drawIndexed(t.ni, 1, t.pi, 0, 0);
        }
      }
      if (desenha_tampa && !g.tampa_transp.empty()) {
        cb->setGraphicsPipeline(g.pipe_tampa_t.get());
        cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
        const QRhiCommandBuffer::VertexInput vi(g.tampa.vb.get(), 0);
        cb->setVertexInput(0, 1, &vi, g.tampa.ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
        for (const Gpu::TampaTransp& t : g.tampa_transp) {
          const QRhiCommandBuffer::DynamicOffset off(1, quint32(t.slot * g.passo_t));
          cb->setShaderResources(g.srbt.get(), 1, &off);
          cb->drawIndexed(t.ni, 1, t.pi, 0, 0);
        }
      }
      if (!dsel.empty() || (desenha_tampa && !g.tampa_sel.empty())) {
        const QRhiCommandBuffer::DynamicOffset off0(0, 0);
        auto desenhar = [&](const Gpu::Sel& s) {
          const QRhiCommandBuffer::VertexInput vi(s.e->vb.get(), 0);
          cb->setVertexInput(0, 1, &vi, s.e->ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
          cb->drawIndexed(s.ni, 1, s.pi, 0, 0);
        };
        auto desenhar_tampa = [&](const Gpu::TampaSel& s) { cb->drawIndexed(s.ni, 1, s.pi, 0, 0); };
        const QRhiCommandBuffer::VertexInput vi_tampa(g.tampa.vb.get(), 0);
        if (g.sel_tem_opaca) {
          cb->setGraphicsPipeline(corte_ativo ? g.pip_fill_c.get() : g.pip_fill.get()); cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
          cb->setShaderResources(g.srbd.get(), 1, &off0);
          for (const Gpu::Sel& s : dsel) if (s.alfa >= 1.0f) desenhar(s);
        }
        if (desenha_tampa && g.tampa_sel_tem_opaca) {
          cb->setGraphicsPipeline(g.pip_fill_tampa.get()); cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
          cb->setShaderResources(g.srbd.get(), 1, &off0);
          cb->setVertexInput(0, 1, &vi_tampa, g.tampa.ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
          for (const Gpu::TampaSel& s : g.tampa_sel) if (s.alfa >= 1.0f) desenhar_tampa(s);
        }
        if (g.sel_tem_transp) {
          cb->setGraphicsPipeline(corte_ativo ? g.pip_fill_t_c.get() : g.pip_fill_t.get()); cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
          cb->setShaderResources(g.srbd.get(), 1, &off0);
          for (const Gpu::Sel& s : dsel) if (s.alfa < 1.0f) {
            cb->setBlendConstants(QColor::fromRgbF(s.alfa, s.alfa, s.alfa, s.alfa));  // RGB = alfa tambem: o D3D11 le o fator constante pelo RGB, o OpenGL pelo alfa
            desenhar(s);
          }
        }
        if (desenha_tampa && g.tampa_sel_tem_transp) {
          cb->setGraphicsPipeline(g.pip_fill_t_tampa.get()); cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
          cb->setShaderResources(g.srbd.get(), 1, &off0);
          cb->setVertexInput(0, 1, &vi_tampa, g.tampa.ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
          for (const Gpu::TampaSel& s : g.tampa_sel) if (s.alfa < 1.0f) {
            cb->setBlendConstants(QColor::fromRgbF(s.alfa, s.alfa, s.alfa, s.alfa));
            desenhar_tampa(s);
          }
        }
        if (!dsel.empty()) {
          cb->setGraphicsPipeline(corte_ativo ? g.pip_mask_c.get() : g.pip_mask.get()); cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
          cb->setShaderResources(g.srbd.get(), 1, &off0); cb->setStencilRef(1);
          for (const Gpu::Sel& s : dsel) desenhar(s);
        }
        if (desenha_tampa && !g.tampa_sel.empty()) {
          cb->setGraphicsPipeline(g.pip_mask.get()); cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
          cb->setShaderResources(g.srbd.get(), 1, &off0); cb->setStencilRef(1);
          cb->setVertexInput(0, 1, &vi_tampa, g.tampa.ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
          for (const Gpu::TampaSel& s : g.tampa_sel) desenhar_tampa(s);
        }
        if (!dsel.empty()) {
          cb->setGraphicsPipeline(corte_ativo ? g.pip_ring_c.get() : g.pip_ring.get()); cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
          for (int b = 1; b < 9; ++b) {  // contorno = 8 cópias da peça deslocadas; só aparecem fora da máscara
            const QRhiCommandBuffer::DynamicOffset off(0, quint32(b * g.passo_d));
            cb->setShaderResources(g.srbd.get(), 1, &off); cb->setStencilRef(1);
            for (const Gpu::Sel& s : dsel) desenhar(s);
          }
        }
        if (desenha_tampa && !g.tampa_sel.empty()) {
          cb->setGraphicsPipeline(g.pip_ring.get()); cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
          cb->setVertexInput(0, 1, &vi_tampa, g.tampa.ib.get(), 0, QRhiCommandBuffer::IndexUInt32);
          for (int b = 1; b < 9; ++b) {
            const QRhiCommandBuffer::DynamicOffset off(0, quint32(b * g.passo_d));
            cb->setShaderResources(g.srbd.get(), 1, &off); cb->setStencilRef(1);
            for (const Gpu::TampaSel& s : g.tampa_sel) desenhar_tampa(s);
          }
        }
      }
      if (g.nl_ > 0 && g.vbl) {
        cb->setGraphicsPipeline(g.pipe_l.get());
        cb->setViewport({0, 0, float(alvo.width()), float(alvo.height())});
        cb->setShaderResources(g.srb.get());
        const QRhiCommandBuffer::VertexInput vi(g.vbl.get(), 0);
        cb->setVertexInput(0, 1, &vi);
        cb->draw(g.nl_);
      }
      QRhiResourceUpdateBatch* rub2 = nullptr;
      if (pedida && !rb) { rb = std::make_unique<QRhiReadbackResult>(); rub2 = g.rhi->nextResourceUpdateBatch(); rub2->readBackTexture(QRhiReadbackDescription(), rb.get()); }
      cb->endPass(rub2);
      const auto fim = g.rhi->endFrame(g.sc.get());
      if (fim == QRhi::FrameOpDeviceLost) return Fim::Perdido;
      { std::lock_guard<std::mutex> l(mc_); quadro_ = {c, alvo.width(), alvo.height(), perto, true}; }  // Câmera, tamanho e perto do quadro apresentado
      if (!dsel.empty()) ++quadros_dest;
      if (corte_ativo) ++quadros_corte;
      const double t = agora_ms();  // quadro apresentado (armadilha 6)
      { std::lock_guard<std::mutex> l(mq_); anel_[n_++ % anel_.size()] = {t, seq_placa_}; }
      if (rb && !rb->data.isEmpty()) {
        QImage im(reinterpret_cast<const uchar*>(rb->data.constData()), rb->pixelSize.width(), rb->pixelSize.height(),
                  rb->format == QRhiTexture::BGRA8 ? QImage::Format_ARGB32 : QImage::Format_RGBA8888);
        if (g.rhi->isYUpInFramebuffer()) im = im.flipped(Qt::Vertical);
        im = im.convertToFormat(QImage::Format_RGBA8888);
        std::lock_guard<std::mutex> l(m_);
        if (cap_pedida_) {
          cap_w_ = im.width(); cap_h_ = im.height();
          cap_.assign(reinterpret_cast<const char*>(im.constBits()), size_t(im.sizeInBytes()));
          cap_pedida_ = false; cap_pronta_ = true; cv_.notify_all();
        }
        rb.reset();
      }
      g.rb_pendente = (rb != nullptr);
    }
    return Fim::Parar;
  }
  void ociosa(Gpu& g) {  // Antes de destruir a QRhi, a GPU fica ociosa (o `Flush` final do WARP não encontra trabalho em voo)
    g.rhi->finish();
#ifdef Q_OS_WIN
    if (!gl_) if (auto* nh = static_cast<const QRhiD3D11NativeHandles*>(g.rhi->nativeHandles())) if (nh->context) {
      auto* cx = static_cast<ID3D11DeviceContext*>(nh->context); cx->ClearState(); cx->Flush();
    }
#endif
  }
  void laco() {
#ifdef Q_OS_WIN
    timeBeginPeriod(1);
#endif
    try {
      for (int falhas = 0; !parar_;) {
        auto gp = std::make_unique<Gpu>(); Gpu& g = *gp;  // destruído ao sair do bloco, NESTA thread (salvo o abandono: ver abaixo)
        if (!criar(g)) {
          { std::lock_guard<std::mutex> l(m_); info_ = "ERRO: QRhi não pôde ser criada"; }
          if (++falhas >= 3) break;  // `rodando` vira falso: viva() informa
          std::this_thread::sleep_for(std::chrono::milliseconds(100)); continue;
        }
        falhas = 0;
        const Fim fim = quadros(g);
        if (fim == Fim::Parar) ociosa(g);
        if (fim == Fim::Parar && trava_ms_ > 0) std::this_thread::sleep_for(std::chrono::milliseconds(trava_ms_.exchange(0)));  // gancho de teste: finge o travamento do `~QRhi`; não olha `parar_`
        if (fim == Fim::Parar && abandonada_) { (void)gp.release(); break; }  // ninguém mais espera: janela e superfície podem não existir; a placa vaza de propósito. Corrida mínima aceita (ver soltar_superficie): se o estouro vier logo depois desta checagem, ~Gpu ainda toca janela/contexto; idem abandono com a thread dentro de `criar()` (setWindow em janela já apagada)
        if (perdida_.exchange(false)) (void)g.sc.release();  // swapchain perdida: vaza de propósito, nunca é destruída
        if (fim == Fim::Parar) break;
      }
    } catch (const std::exception& e) {
      std::lock_guard<std::mutex> l(m_); info_ = std::string("ERRO: ") + e.what();
    } catch (...) {
      std::lock_guard<std::mutex> l(m_); info_ = "ERRO: exceção desconhecida";
    }
#ifdef Q_OS_WIN
    timeEndPeriod(1);
#endif
    { std::lock_guard<std::mutex> l(m_); rodando_ = false; cv_.notify_all(); }
    terminou_ = true;  // ÚLTIMA coisa: depois disto a thread da janela pode fazer o join
  }
  void pedir_tampa(const ChaveTampa& chave, std::vector<std::array<double, 4>> planos) {
    {
      std::lock_guard<std::mutex> lt(th_t_m_);
      if (!th_tampa_.joinable()) th_tampa_ = std::thread([et = et_] { laco_tampa(et); });
    }
    const uint64_t s = ++et_->seq_enviada;
    std::lock_guard<std::mutex> l(et_->mt);
    if (!et_->acordar) et_->acordar = [w = weak_from_this()] { if (auto p = w.lock()) p->acordar(); };
    et_->pedido = {chave, std::move(planos), s};
    et_->tem_pedido = true;
    et_->cancelar = false;
    et_->cv.notify_one();
  }
  static void laco_tampa(std::shared_ptr<EstadoTampa> et) {
    for (;;) {
      PedidoTampa ped;
      std::vector<std::pair<std::shared_ptr<Dados>, std::shared_ptr<DadosTampaLote>>> cache_local;
      {
        std::unique_lock<std::mutex> l(et->mt);
        et->cv.wait(l, [&] { return et->sair || et->tem_pedido; });
        if (et->sair) break;
        ped = std::move(et->pedido);
        et->tem_pedido = false;
        if (et->cache_cortev != ped.chave.cortev) { et->cache.clear(); et->cache_cortev = ped.chave.cortev; }
        cache_local = et->cache;
      }
      const auto t0 = Rel::now();
      std::vector<std::shared_ptr<DadosTampaLote>> res_lotes;
      res_lotes.reserve(ped.chave.pos.size());
      int total_tri = 0; int64_t total_cascas = 0; bool abortado = false;
      auto cancelado = [&] { return et->cancelar.load() || et->seq_enviada.load() != ped.seq; };
      for (const auto& d : ped.chave.pos) {
        if (cancelado()) { abortado = true; break; }
        std::shared_ptr<DadosTampaLote> dl;
        for (const auto& par : cache_local) if (par.first.get() == d.get()) { dl = par.second; break; }
        if (!dl) {
          dl = std::make_shared<DadosTampaLote>();
          if (!ped.planos.empty() && !d->objs.empty()) {
            for (const auto& o : d->objs) {
              if (cancelado()) { abortado = true; break; }
              if (o.ni == 0 || o.nv == 0) continue;
              std::vector<uint32_t> loc(o.ni); bool ok = true;
              for (uint32_t k = 0; k < o.ni; ++k) {
                const uint32_t x = d->i[o.pi + k];
                if (x < o.pv || x - o.pv >= o.nv) { ok = false; break; }
                loc[k] = x - o.pv;
              }
              ResultadoTampa rt = ok
                ? secao_malha(reinterpret_cast<const VerticeTampa*>(d->v.data()) + o.pv, o.nv, loc.data(), o.ni, ped.planos)
                : secao_malha(reinterpret_cast<const VerticeTampa*>(d->v.data()), d->v.size() / BYTES_VERTICE, d->i.data() + o.pi, o.ni, ped.planos);
              dl->cascas_descartadas += int64_t(rt.cascas_descartadas);
              if (!rt.indices.empty()) {
                const uint32_t bv = uint32_t(dl->vertices.size()), bi = uint32_t(dl->indices.size());
                dl->vertices.insert(dl->vertices.end(), rt.vertices.begin(), rt.vertices.end());
                dl->indices.reserve(dl->indices.size() + rt.indices.size());
                for (uint32_t idx : rt.indices) dl->indices.push_back(bv + idx);
                dl->objs.push_back({o.guid, bi, uint32_t(rt.indices.size())});
              }
            }
          }
          if (abortado) break;
        }
        total_tri += int(dl->indices.size() / 3);
        total_cascas += dl->cascas_descartadas;
        res_lotes.push_back(std::move(dl));
      }
      if (!abortado) {
        const double ms = std::chrono::duration<double, std::milli>(Rel::now() - t0).count();
        std::function<void()> acordar_fn;
        {
          std::lock_guard<std::mutex> l(et->mt);
          if (!et->sair && !cancelado()) {
            et->cache.clear();
            for (size_t i = 0; i < ped.chave.pos.size(); ++i) et->cache.emplace_back(ped.chave.pos[i], res_lotes[i]);
            et->cache_cortev = ped.chave.cortev;
            et->resultado.chave = std::move(ped.chave);
            et->resultado.lotes = std::move(res_lotes);
            et->resultado.triangulos = total_tri;
            et->resultado.cascas_descartadas = total_cascas;
            et->resultado.tempo_ms = ms;
            et->resultado.cortev = et->resultado.chave.cortev;
            et->resultado.valido = true;
            acordar_fn = et->acordar;
          }
        }
        if (acordar_fn) acordar_fn();
      }
    }
  }
  bool gl_;
  std::atomic<bool> software_{false};
  std::mutex m_, mq_, th_m_, th_t_m_, m_acorda_; std::condition_variable cv_, cv_acorda_; std::thread th_, th_tampa_;
  uint64_t pedido_ = 1;
  QWindow* win_ = nullptr; QOffscreenSurface* fb_ = nullptr; QSurfaceFormat fmt_;
  bool rodando_ = false, solto_ = false, cap_pedida_ = false, cap_pronta_ = false;
  int64_t seq_placa_ = 0;  // só a thread de desenho toca
  std::string info_, cap_; int cap_w_ = 0, cap_h_ = 0;
  std::array<std::tuple<double, int64_t>, 4096> anel_{}; size_t n_ = 0;
};

// Janela nativa. Os eventos chegam pela thread da janela e só mexem em atômicos do Motor.
class Janela : public QWindow {
 public:
  Janela(std::shared_ptr<Motor> m, bool gl) : m_(std::move(m)), fb_(new QOffscreenSurface(nullptr, this)) {
#ifdef Q_OS_WIN
    if (!gl) setSurfaceType(QSurface::Direct3DSurface);
#endif
    if (gl) {  // o formato do GL tem de pedir profundidade e stencil (24/8, como o antigo adjustedFormat); o padrão do Qt pode não ter buffer de profundidade no framebuffer da janela
      QSurfaceFormat f = QSurfaceFormat::defaultFormat(); f.setDepthBufferSize(24); f.setStencilBufferSize(8);
      setSurfaceType(QSurface::OpenGLSurface); setFormat(f); fb_->setFormat(f); fb_->create();
    }
    resize(320, 240);
    m_->dpr_ = devicePixelRatio();
    QObject::connect(this, &QWindow::screenChanged, this, [this](QScreen*) { m_->dpr_ = devicePixelRatio(); m_->acordar(); });
    m_->ligar(this, fb_);  // fb_ é filha desta janela: some junto, depois da thread
    // A saída do programa para a thread antes de a QGuiApplication sumir (caso "sair" do teste).
    QObject::connect(QCoreApplication::instance(), &QCoreApplication::aboutToQuit, this, [m = m_] { m->parar(); });
  }
  ~Janela() override { m_->desligar(); }  // para e ESPERA a thread de desenho antes de a janela deixar de existir
 protected:
  void exposeEvent(QExposeEvent* e) override {
    m_->exposta = isExposed(); m_->dpr_ = devicePixelRatio();
    if (e) ++m_->expose_v_;
    m_->acordar();
  }
  void resizeEvent(QResizeEvent* e) override { m_->dpr_ = devicePixelRatio(); m_->acordar(); QWindow::resizeEvent(e); }
  bool event(QEvent* e) override {
    if (e->type() == QEvent::PlatformSurface) {
      const auto st = static_cast<QPlatformSurfaceEvent*>(e)->surfaceEventType();
      if (st == QPlatformSurfaceEvent::SurfaceAboutToBeDestroyed) m_->soltar_superficie();
      else if (st == QPlatformSurfaceEvent::SurfaceCreated) m_->acordar();
    } else if (e->type() == QEvent::Show || e->type() == QEvent::UpdateRequest) {
      m_->acordar();
    }
    return QWindow::event(e);
  }
 private:
  std::shared_ptr<Motor> m_; QOffscreenSurface* fb_;
};

class Viewport {  // o Qt é dono do contêiner (depois de posto num layout); esta classe só guarda o Motor e um ponteiro fraco. Erros: std::invalid_argument / std::runtime_error
 public:
  explicit Viewport(bool gl) : m_(std::make_shared<Motor>(gl)) {
    if (!QGuiApplication::instance()) throw std::runtime_error("crie a QApplication antes da Cena");
    cont_ = QWidget::createWindowContainer(new Janela(m_, gl), nullptr);
  }
  ~Viewport() {
    m_->parar();
    if (cont_ && !cont_->parent()) { if (QThread::currentThread() == cont_->thread()) delete cont_.data(); else cont_->deleteLater(); }
  }
  uintptr_t viewport_ptr() const { return reinterpret_cast<uintptr_t>(cont_.data()); }
  void iniciar() { m_->iniciar(); }
  void parar() { m_->parar(); }
  bool viva() { return m_->viva(); }
  int64_t adicionar_lote(const LoteBruto& lote) { const auto seq = m_->cena_.adicionar_lote(lote); m_->acordar(); return seq; }  // valida/copia sem o mutex do Motor
  void limpar() {
    m_->cena_.limpar();
    {
      std::lock_guard<std::mutex> l(m_->ms_);
      m_->sel_.clear(); ++m_->selv_; m_->ocultos_.clear(); ++m_->ocultosv_;
      m_->transparentes_.clear(); ++m_->transpv_;
      m_->planos_ = {}; m_->nplanos_ = 0; ++m_->cortev_; m_->t_corte_mudou_ = Rel::now();
      m_->linhas_.clear(); ++m_->linhasv_;
    }
    m_->tampa_versao_placa_ = 0;
    ++m_->et_->seq_enviada;
    {
      std::lock_guard<std::mutex> l(m_->et_->mt);
      m_->et_->tem_pedido = false; m_->et_->cache.clear(); m_->et_->cache_cortev = ~0ull; m_->et_->resultado = {};
    }
    m_->acordar();
  }  // seleção, ocultos, transparentes, corte e linhas não vazam entre cenas; mantém tampa_ativa_
  void definir_linhas(const float* segs, const float* cores, size_t n) {  // TROCA o conjunto; valida tudo antes (erro = invalid_argument, nada muda)
    if (n > 4096) throw std::invalid_argument("definir_linhas: máximo de 4096 segmentos");
    std::vector<float> novo;
    if (n > 0) {
      novo.resize(n * 12);
      for (size_t i = 0; i < n; ++i) {
        const float* s = segs + i * 6;
        const float* c = cores + i * 3;
        float* dst = novo.data() + i * 12;
        std::copy_n(s, 3, dst); std::copy_n(c, 3, dst + 3);
        std::copy_n(s + 3, 3, dst + 6); std::copy_n(c, 3, dst + 9);
        for (int k : {0, 1, 2, 6, 7, 8}) if (!std::isfinite(dst[k])) throw std::invalid_argument("definir_linhas: coordenada com NaN ou infinito");
        for (int k : {3, 4, 5}) if (!std::isfinite(dst[k]) || dst[k] < 0.0f || dst[k] > 1.0f) throw std::invalid_argument("definir_linhas: cor fora de [0, 1]");
      }
    }
    { std::lock_guard<std::mutex> l(m_->ms_); m_->linhas_ = std::move(novo); ++m_->linhasv_; }
    m_->acordar();
  }
  void definir_corte(const std::vector<std::array<double, 4>>& planos) {  // TROCA o conjunto; valida tudo antes (erro = invalid_argument, nada muda)
    if (planos.size() > 6) throw std::invalid_argument("definir_corte: máximo de 6 planos");
    std::array<float, 24> novo{};
    for (size_t i = 0; i < planos.size(); ++i) {
      const auto& p = planos[i];
      for (double v : p) if (!std::isfinite(v)) throw std::invalid_argument("definir_corte: plano com NaN ou infinito");
      const double comp = std::sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]);
      if (!(comp >= 1e-9)) throw std::invalid_argument("definir_corte: normal degenerada");
      for (size_t k = 0; k < 4; ++k) {
        const float f = float(p[k] / comp);
        if (!std::isfinite(f)) throw std::invalid_argument("definir_corte: plano com NaN ou infinito após conversão para float32");
        novo[i * 4 + k] = f;
      }
    }
    { std::lock_guard<std::mutex> l(m_->ms_); m_->planos_ = novo; m_->nplanos_ = int(planos.size()); ++m_->cortev_; m_->t_corte_mudou_ = Rel::now(); }
    m_->acordar();
  }
  void definir_tampa_corte(bool ativa) {
    bool mudou = false;
    {
      std::lock_guard<std::mutex> l(m_->ms_);
      if (m_->tampa_ativa_ != ativa) { m_->tampa_ativa_ = ativa; ++m_->tampav_; mudou = true; }
    }
    if (mudou) {
      m_->tampa_versao_placa_ = 0;
      ++m_->et_->seq_enviada;
      {
        std::lock_guard<std::mutex> l(m_->et_->mt);
        m_->et_->tem_pedido = false; m_->et_->resultado.valido = false;
      }
      m_->acordar();
    }
  }
  bool tampa_corte() { std::lock_guard<std::mutex> l(m_->ms_); return m_->tampa_ativa_; }
  std::vector<std::tuple<float, float, float, float>> corte() {
    std::lock_guard<std::mutex> l(m_->ms_);
    std::vector<std::tuple<float, float, float, float>> r;
    r.reserve(size_t(m_->nplanos_));
    for (int i = 0; i < m_->nplanos_; ++i) {
      const size_t k = size_t(i) * 4;
      r.emplace_back(m_->planos_[k], m_->planos_[k + 1], m_->planos_[k + 2], m_->planos_[k + 3]);
    }
    return r;
  }
  void definir_transparencias(const std::map<std::string, double>& itens) {  // TROCA o conjunto; valida tudo antes (erro = invalid_argument, nada muda)
    std::set<std::string> falta;
    std::map<std::string, float> alvo;
    for (const auto& [guid, alfa] : itens) {
      if (!std::isfinite(alfa) || alfa <= 0.0 || alfa > 1.0) throw std::invalid_argument("definir_transparencias: alfa deve estar em (0, 1]");
      const long q = std::lround(alfa * 255.0);
      if (q <= 0) throw std::invalid_argument("definir_transparencias: alfa deve estar em (0, 1]");
      falta.insert(guid);
      if (q < 255) alvo[guid] = float(q) / 255.0f;
    }
    if (!falta.empty()) {
      for (auto& d : m_->cena_.lotes()) { for (auto& o : d->objs) if (falta.erase(o.guid) && falta.empty()) break; if (falta.empty()) break; }
      if (!falta.empty()) throw std::invalid_argument("definir_transparencias: GUID fora da cena: " + *falta.begin());
    }
    { std::lock_guard<std::mutex> l(m_->ms_); m_->transparentes_ = std::move(alvo); ++m_->transpv_; }
    m_->acordar();
  }
  void definir_ocultos(const std::vector<std::string>& guids) {  // TROCA o conjunto; tudo é validado antes (GUID fora da cena = invalid_argument, nada muda)
    std::set<std::string> alvo(guids.begin(), guids.end()), falta = alvo;
    for (auto& d : m_->cena_.lotes()) { for (auto& o : d->objs) if (falta.erase(o.guid) && falta.empty()) break; if (falta.empty()) break; }
    if (!falta.empty()) throw std::invalid_argument("definir_ocultos: GUID fora da cena: " + *falta.begin());
    { std::lock_guard<std::mutex> l(m_->ms_); m_->ocultos_ = std::move(alvo); ++m_->ocultosv_; }
    m_->acordar();
  }
  void definir_selecao(const std::vector<std::string>& guids) {  // TROCA o conjunto; tudo é validado antes (GUID fora da cena = invalid_argument, nada muda)
    std::set<std::string> alvo(guids.begin(), guids.end()), falta = alvo;
    for (auto& d : m_->cena_.lotes()) { for (auto& o : d->objs) if (falta.erase(o.guid) && falta.empty()) break; if (falta.empty()) break; }
    if (!falta.empty()) throw std::invalid_argument("definir_selecao: GUID fora da cena: " + *falta.begin());
    { std::lock_guard<std::mutex> l(m_->ms_); m_->sel_ = std::move(alvo); ++m_->selv_; }
    m_->acordar();
  }
  void definir_estilo(const std::vector<double>& cd, const std::vector<double>& cc, int esp) {  // cores RGB em [0, 1], espessura 1..8 px físicos
    for (const auto* c : {&cd, &cc}) {
      if (c->size() != 3) throw std::invalid_argument("cor: esperados 3 números");
      for (double x : *c) if (!(x >= 0 && x <= 1)) throw std::invalid_argument("cor: componentes em [0, 1]");
    }
    if (esp < 1 || esp > 8) throw std::invalid_argument("espessura: de 1 a 8 pixels");
    {
      std::lock_guard<std::mutex> l(m_->ms_); m_->esp_ = esp; ++m_->estilov_;
      for (int k = 0; k < 3; ++k) { m_->cd_[k] = float(cd[k]); m_->cc_[k] = float(cc[k]); }
    }
    m_->acordar();
  }
  std::shared_ptr<Dados> lote(int64_t seq) { return m_->cena_.lote(seq); }
  std::vector<std::tuple<double, int64_t>> relogio() { return m_->relogio(); }
  std::tuple<int, int, std::string> capturar() { return m_->capturar(); }
  Camera camera() { return m_->cam_.ler(); }
  void definir_camera(const std::optional<std::array<double, 3>>& alvo, std::optional<double> distancia, std::optional<double> azimute, std::optional<double> elevacao) {
    m_->cam_.modificar([&](Camera& c) {
      if (alvo) std::copy(alvo->begin(), alvo->end(), c.alvo);
      if (distancia) c.distancia = std::clamp(*distancia, 0.1, 10000.0);
      if (azimute) c.azimute = *azimute;
      if (elevacao) c.elevacao = std::clamp(*elevacao, -89.0, 89.0);
    });
    m_->acordar();
  }
  // Da thread da janela; só enfileiram (a thread de desenho aplica, na ordem). dx, dy em pixels do mouse.
  void orbitar(double dx, double dy) { m_->cam_.enfileirar({Entrada::Orbitar, dx, dy}); m_->acordar(); }
  void mover(double dx, double dy) { m_->cam_.enfileirar({Entrada::Mover, dx, dy}); m_->acordar(); }
  void aproximar(double fator) {
    if (!(fator > 0) || std::isinf(fator)) throw std::invalid_argument("fator deve ser maior que zero");
    m_->cam_.enfileirar({Entrada::Aproximar, fator, 0});
    m_->acordar();
  }
  void enquadrar() { m_->cam_.enfileirar({Entrada::Enquadrar, 0, 0}); m_->acordar(); }
  void animar_orbita(double graus_por_s) { m_->cam_.animar(graus_por_s); m_->acordar(); }  // por relógio, não por quadro
  void parar_animacao() { m_->cam_.animar(0); m_->acordar(); }
  int64_t atualizar(const LoteBruto* lote_novo, std::set<std::string> guids_remover) {
    const auto seq = m_->cena_.atualizar(lote_novo, std::move(guids_remover)); m_->acordar(); return seq;
  }
  Estatisticas estatisticas() { return m_->estatisticas(); }
  // (x, y) em pixels LÓGICOS (os do mouse do Qt); o pixel físico do backbuffer é lógico * devicePixelRatio. Câmera, tamanho e `perto` vêm juntos do último
  // quadro apresentado; trabalha sobre cópia imutável dos dados (nenhum mutex do Motor é pedido).
  std::optional<std::string> selecionar(double x, double y) {
    const Raio r = raio_pixel_(x, y, "selecionar");
    std::set<std::string> oc; std::array<float, 24> pl{}; int np = 0;
    { std::lock_guard<std::mutex> l(m_->ms_); oc = m_->ocultos_; pl = m_->planos_; np = m_->nplanos_; }
    return obim::selecionar(m_->cena_.lotes(), r, oc.empty() ? nullptr : &oc, pl.data(), np);
  }
  std::tuple<std::tuple<double, double, double>, std::tuple<double, double, double>> raio(double x, double y) {
    const Raio r = raio_pixel_(x, y, "raio");
    return {{r.o[0], r.o[1], r.o[2]}, {r.d[0], r.d[1], r.d[2]}};
  }
  std::optional<std::array<double, 3>> ponto_em(double x, double y) {
    const Raio r = raio_pixel_(x, y, "ponto_em");
    std::set<std::string> oc; std::array<float, 24> pl{}; int np = 0;
    { std::lock_guard<std::mutex> l(m_->ms_); oc = m_->ocultos_; pl = m_->planos_; np = m_->nplanos_; }
    return obim::ponto_em(m_->cena_.lotes(), r, oc.empty() ? nullptr : &oc, pl.data(), np);
  }
  std::vector<std::optional<ResultadoAcerto>> acertos(const double* pixels, size_t n) {
    Motor::Quadro q; const double r = quadro_atual_(q, "acertos");
    std::set<std::string> oc; std::array<float, 24> pl{}; int np = 0;
    { std::lock_guard<std::mutex> l(m_->ms_); oc = m_->ocultos_; pl = m_->planos_; np = m_->nplanos_; }
    return obim::acertos(m_->cena_.lotes(), q.c, q.larg, q.alt, q.perto, r, pixels, n, oc.empty() ? nullptr : &oc, pl.data(), np);
  }
  std::vector<bool> visiveis(const double* pontos, size_t n) {
    Motor::Quadro q; quadro_atual_(q, "visiveis");
    std::set<std::string> oc; std::array<float, 24> pl{}; int np = 0;
    { std::lock_guard<std::mutex> l(m_->ms_); oc = m_->ocultos_; pl = m_->planos_; np = m_->nplanos_; }
    return obim::visiveis(m_->cena_.lotes(), q.c, q.perto, pontos, n, oc.empty() ? nullptr : &oc, pl.data(), np);
  }
  std::optional<MalhaObjeto> geometria(const std::string& guid, int64_t max_triangulos) {
    return obim::geometria_objeto(m_->cena_.lotes(), guid, max_triangulos);
  }
  std::vector<double> projetar(const double* pontos, size_t n) {
    Motor::Quadro q; const double r = quadro_atual_(q, "projetar");
    return obim::projetar_pontos(q.c, q.larg, q.alt, r, pontos, n);
  }
  void definir_escala_teste(double r) {  // gancho de teste: usa r (> 0) no lugar do devicePixelRatio real
    if (!std::isfinite(r) || r <= 0) throw std::invalid_argument("escala deve ser maior que zero");
    m_->escala_teste_ = r;
  }
  void travar_desenho_teste(int ms) {  // gancho de teste: na próxima parada, a thread dorme `ms` antes de destruir a placa (finge o travamento do WARP)
    if (ms < 0) throw std::invalid_argument("ms deve ser zero ou maior");
    m_->trava_ms_ = ms;
  }
  void definir_sob_demanda(bool ativa) { m_->definir_sob_demanda(ativa); }
  void perder_contexto() { m_->perder = true; m_->acordar(); }  // gancho de teste: simula FrameOpDeviceLost
  std::string info() { return m_->info(); }
  bool desenho_por_software() { return m_->software(); }  // true quando não há placa de vídeo compatível
  std::string aviso() { return m_->aviso(); }  // texto para mostrar ao usuário; vazio com placa de vídeo
 private:
  double quadro_atual_(Motor::Quadro& q, const char* quem) {
    { std::lock_guard<std::mutex> l(m_->mc_); q = m_->quadro_; }
    if (!q.ok || q.larg <= 0 || q.alt <= 0) throw std::invalid_argument(std::string(quem) + ": sem quadro apresentado");
    double r = m_->escala_teste_.load(); return r > 0 ? r : m_->dpr_.load();
  }
  Raio raio_pixel_(double x, double y, const char* quem) {
    Motor::Quadro q; const double r = quadro_atual_(q, quem);
    const double px = x * r, py = y * r;
    if (!std::isfinite(x) || !std::isfinite(y) || x < 0 || y < 0 || px >= q.larg || py >= q.alt)
      throw std::invalid_argument(std::string(quem) + ": ponto fora da janela");
    return raio_do_pixel(q.c, q.larg, q.alt, px, py, q.perto);
  }
  std::shared_ptr<Motor> m_; QPointer<QWidget> cont_;
};
}  // namespace obim
