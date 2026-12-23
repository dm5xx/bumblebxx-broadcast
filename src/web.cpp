// Web UI: status, settings, firmware update (esp_http_server)
#include "web.h"
#include "config.h"
#include "bridge.h"
#include "logo.h"
#include "port.h"
#include "esp_http_server.h"
#include "esp_ota_ops.h"
#include "esp_app_desc.h"
#include "esp_timer.h"
#include "mbedtls/base64.h"
#include <algorithm>
#include <cstring>
#include <cstdlib>
#include <memory>
#include <string>
#include <vector>

namespace web {
namespace {

const char* TAG = "web";

const char HEAD[] = R"HTML(<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>bumblebxx broadcast</title>
<link rel=icon href=/logo.svg type="image/svg+xml"><style>
:root{--lime:#8be022;--orange:#f5a01e;--red:#e5322d;--steel:#4682b4;--txt:#fff;--mut:#9aa7b4;--card:#252a31;--line:#3a414b}
*{box-sizing:border-box}body{margin:0;font-family:Nunito,system-ui,sans-serif;color:var(--txt);min-height:100vh;
background:linear-gradient(160deg,#1f242b,#15191e 70%)}
header{display:flex;align-items:center;flex-wrap:wrap;gap:6px 22px;padding:12px 22px;border-bottom:3px solid var(--lime);background:#000}
.logo{height:52px;width:auto}nav{display:flex;gap:6px}
.tab{background:none;border:0;color:var(--txt);font:inherit;font-weight:700;font-size:1.05em;padding:8px 16px;border-radius:8px;cursor:pointer;border-bottom:3px solid transparent}
.tab.on{background:#4a5059;border-bottom-color:var(--orange)}
.pill{display:inline-block;border:2px solid var(--lime);color:var(--lime);border-radius:999px;padding:3px 12px;font-weight:700;font-size:.85em;white-space:nowrap}
.pill.o{border-color:var(--orange);color:var(--orange)}.pill.r{border-color:var(--red);color:var(--red)}.pill.s{border-color:var(--steel);color:#8fb6da}
.pills{display:flex;gap:10px;margin-left:auto}
main{max-width:1100px;margin:auto;padding:22px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin-bottom:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}.grid .card{margin:0}
.k{color:var(--mut);font-weight:700;font-size:.9em}.ttl{display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px;font-weight:800;margin-bottom:6px}
.big{font-size:3.6em;font-weight:800;line-height:1.05}.big small{font-size:.32em;color:var(--mut)}
.box{display:inline-block;border:2px solid var(--lime);color:var(--lime);border-radius:6px;padding:4px 12px;font-weight:800;font-size:1.25em;margin:8px 8px 0 0}
.box.o{border-color:var(--orange);color:var(--orange)}.ip{font-size:1.25em;font-weight:800}
.st{display:grid;grid-template-columns:auto 1fr;gap:2px 14px;margin-top:8px;font-size:.92em}.st span:nth-child(odd){color:var(--mut)}
table{width:100%;border-collapse:collapse}td,th{padding:6px 4px;border-bottom:1px solid var(--line);text-align:left}th{color:var(--mut);font-weight:700}
label{display:block;margin:12px 0 4px;color:var(--mut);font-weight:700}small{color:var(--mut);font-weight:400}
input,textarea{width:100%;padding:9px;background:#1b2026;color:var(--txt);border:1px solid var(--line);border-radius:6px;font:inherit}
input:focus,textarea:focus{outline:none;border-color:var(--lime)}textarea{height:8em}input[type=checkbox]{width:auto;accent-color:var(--lime)}
.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.btn{margin-top:16px;padding:9px 20px;border-radius:8px;font:inherit;font-weight:800;cursor:pointer;background:none;border:2px solid var(--lime);color:var(--lime)}
.btn:hover{background:var(--lime);color:#15191e}.btn.o{border-color:var(--orange);color:var(--orange)}.btn.o:hover{background:var(--orange);color:#15191e}
.btn.r{border-color:var(--red);color:var(--red)}.btn.r:hover{background:var(--red);color:#fff}
.err{color:var(--red);font-weight:700}
.bar{height:10px;background:#1b2026;border:1px solid var(--line);border-radius:5px;margin-top:14px;overflow:hidden}
.bar div{height:100%;width:0;background:var(--orange);transition:width .2s}.bar.ok div{background:var(--lime)}.bar.bad div{background:var(--red)}[hidden]{display:none!important}
::-webkit-scrollbar{width:12px;height:12px}::-webkit-scrollbar-track,::-webkit-scrollbar-corner{background:#0f1012}::-webkit-scrollbar-thumb{background:#33373f;border-radius:6px;border:3px solid #0f1012}::-webkit-scrollbar-thumb:hover{background:#808080}::-webkit-scrollbar-thumb:active{background:#ffb347}@supports not selector(::-webkit-scrollbar){html{scrollbar-color:#33373f #0f1012}}td,th{overflow-wrap:break-word}@media(max-width:600px){table{display:block;overflow-x:auto}}</style></head><body>)HTML";

const char STATUS_JS[] = R"HTML(<script>
const $=i=>document.getElementById(i);
function tab(t){for(const b of document.querySelectorAll('.tab'))b.classList.toggle('on',b.dataset.t==t);
for(const s of document.querySelectorAll('main>section'))s.hidden=s.id!=t;location.hash=t}
for(const b of document.querySelectorAll('.tab'))b.onclick=()=>tab(b.dataset.t);tab((location.hash||'#st').slice(1));
const cls={up:'',connecting:'o',hello:'o',down:'r'},lbl={up:'connected',connecting:'connecting',hello:'handshake',down:'down'};
const why=(p,t)=>({refused:['TCP port?',`Port ${t} refused. Is bumblebxx broadcast running there with TCP port ${t}?`],
hello:['TCP port?',`No bumblebxx broadcast answering on port ${t}. Check the TCP port.`],
key:['key','Shared key does not match.'],
unreach:['offline','Unreachable (check WireGuard/routing).'],timeout:['offline','No response (node off or unreachable).'],
dead:['lost','Connection lost, reconnecting.'],io:['closed','Connection closed, reconnecting.'],proto:['error','Invalid data received.']}[p.err]
||(p.state!='up'&&p.dir=='in'?['waiting',`Waiting for this node to connect (it initiates). If this persists, check its TCP port (here ${t}).`]:null));
function up(s){const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return(d?d+'d ':'')+h+'h '+m+'m'}
async function u(){try{const s=await(await fetch('/status.json')).json();
const n=s.peers.length,k=s.peers.filter(p=>p.state=='up').length,bad=s.peers.some(p=>p.state!='up'&&['refused','hello'].includes(p.err));
$('pp').className='pill '+(n&&k==n?'':k?'o':'r');$('pp').textContent=n?k+'/'+n+' peers connected':'no peers';
$('pw').hidden=!bad;
$('hk').textContent=k;$('hn').textContent='/ '+n;$('hs').className='pill '+(n&&k==n?'':k?'o':'r');$('hs').textContent=n&&k==n?'connected':k?'partial':'disconnected';
$('hm').textContent=s.name+' · '+s.ip+' · TCP '+s.tcpPort+' · Uptime '+up(s.uptime);
const lp=s.ports.filter(p=>p.listen);
$('hp').innerHTML=(lp.map(p=>`<span class=box>${p.port}</span>`).join('')||'<span class="box o">no listened ports</span>')+'<span class="box o">UDP</span>';
$('pc').innerHTML=s.peers.map(p=>{const w=p.state=='up'?null:why(p,s.tcpPort),hard=['refused','hello','key'].includes(p.err);
return `<div class=card><div class=ttl><span class=ip>${p.ip}</span><span class="pill ${cls[p.state]}">${lbl[p.state]}</span>${w?`<span class="pill ${hard?'r':'o'}">${w[0]}</span>`:''}</div>
${w?`<p class=${hard?'err':'k'}>${w[1]}</p>`:''}
<div class=st><span>Direction</span><span>${p.dir=='out'?'outgoing':'incoming'}</span><span>RX</span><span>${p.rx}</span><span>TX</span><span>${p.tx}</span>
<span>Drops</span><span>${p.drops}</span><span>Connections</span><span>${p.connects}</span></div></div>`}).join('')||'<div class=card><span class=k>No nodes configured</span></div>';
$('pt').innerHTML='<tr><th>Port</th><th>listened</th><th>received locally</th><th>sent locally</th><th>errors</th></tr>'+s.ports.map(p=>`<tr><td>${p.port}</td><td>${p.listen?'yes':'–'}</td><td>${p.in}</td><td>${p.out}</td><td>${p.err}</td></tr>`).join('');
$('mx').textContent=`Heap ${s.heap} B · own dropped ${s.ownDrops} · echoes ${s.dupDrops} · rejected ${s.rejected}`+(s.otherOut?` · other ports sent ${s.otherOut}`:'');
}catch(e){}}u();setInterval(u,2000);</script>)HTML";

// Firmware upload with progress (file is sent raw, no multipart)
const char FW_JS[] = R"HTML(<script>
function fw(){const f=$('fwf').files[0];if(!f){$('fwm').textContent='Select a firmware.bin first.';return}
const b=$('fwb'),p=$('fwp'),m=$('fwm'),set=(pc,t,c)=>{b.hidden=false;b.className='bar'+(c?' '+c:'');p.style.width=pc+'%';m.textContent=t};
set(0,'Uploading 0 %');const x=new XMLHttpRequest();x.open('POST','/update');
x.upload.onprogress=e=>{if(!e.lengthComputable)return;const pc=Math.round(e.loaded*100/e.total);
set(pc,pc<100?`Uploading ${pc} % (${(e.loaded/1048576).toFixed(2)} / ${(e.total/1048576).toFixed(2)} MB)`:'Verifying firmware …')};
x.onload=()=>{if(x.status==200){set(100,'Update OK, restarting …','ok');setTimeout(()=>location.href='/',9000)}
else set(100,'Error: '+x.responseText,'bad')};
x.onerror=()=>set(100,'Upload aborted','bad');x.send(f)}
</script>)HTML";

std::string esc(const std::string& s) {
    std::string r;
    r.reserve(s.size() + 8);
    for (char ch : s) {
        if (ch == '&') r += "&amp;";
        else if (ch == '<') r += "&lt;";
        else if (ch == '>') r += "&gt;";
        else if (ch == '"') r += "&quot;";
        else r += ch;
    }
    return r;
}

std::string header(bool tabs) {
    std::string h = HEAD;
    h += "<header><a href=/>";
    h += LOGO_FULL_SVG;
    h += "</a>";
    if (tabs)
        h += "<nav><button class=tab data-t=st>Status</button><button class=tab data-t=cf>Settings</button>"
             "<button class=tab data-t=fw>Update</button></nav>"
             "<div class=pills><span class=\"pill r\" id=pw hidden>check TCP port</span><span class=pill id=pp>…</span>"
             "<span class=pill id=lv>live</span></div>";
    h += "</header><main>";
    return h;
}

esp_err_t sendHtml(httpd_req_t* r, const std::string& h) {
    httpd_resp_set_type(r, "text/html; charset=utf-8");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_send(r, h.data(), h.size());
}

esp_err_t page(httpd_req_t* r, const char* status, const std::string& body) {
    httpd_resp_set_status(r, status);
    return sendHtml(r, header(false) + "<div class=card>" + body + "</div></main></body></html>");
}

esp_err_t fail(httpd_req_t* r, const std::string& msg) {
    return page(r, "400 Bad Request",
                "<p class=err>Error: " + esc(msg) + "</p><a class=btn href=/#cf style=text-decoration:none>Back</a>");
}

// ---------------------------------------------------------------- Restart (delayed so the response gets out)

void scheduleRestart() {
    static esp_timer_handle_t t = nullptr;
    if (!t) {
        esp_timer_create_args_t a{};
        a.callback = [](void*) { esp_restart(); };
        a.name = "restart";
        esp_timer_create(&a, &t);
    }
    esp_timer_start_once(t, 600 * 1000);
}

// ---------------------------------------------------------------- Basic auth (user "admin")

bool auth(httpd_req_t* r) {
    if (!cfg::c.adminPass[0]) return true;
    char hdr[200];
    if (httpd_req_get_hdr_value_str(r, "Authorization", hdr, sizeof hdr) == ESP_OK && !strncmp(hdr, "Basic ", 6)) {
        std::string up = std::string("admin:") + cfg::c.adminPass;
        unsigned char enc[128];
        size_t olen = 0;
        if (mbedtls_base64_encode(enc, sizeof enc, &olen, (const unsigned char*)up.data(), up.size()) == 0 &&
            olen == strlen(hdr + 6) && !memcmp(enc, hdr + 6, olen))
            return true;
    }
    httpd_resp_set_status(r, "401 Unauthorized");
    httpd_resp_set_hdr(r, "WWW-Authenticate", "Basic realm=\"bumblebxx broadcast\"");
    httpd_resp_sendstr(r, "Login required");
    return false;
}

// ---------------------------------------------------------------- Form (application/x-www-form-urlencoded)

int hexv(char ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

std::string urlDecode(const std::string& s) {
    std::string r;
    r.reserve(s.size());
    for (size_t i = 0; i < s.size(); i++) {
        if (s[i] == '+') r += ' ';
        else if (s[i] == '%' && i + 2 < s.size() && hexv(s[i + 1]) >= 0 && hexv(s[i + 2]) >= 0) {
            r += char(hexv(s[i + 1]) * 16 + hexv(s[i + 2]));
            i += 2;
        } else r += s[i];
    }
    return r;
}

struct Form {
    std::vector<std::pair<std::string, std::string>> kv;
    bool has(const char* k) const {
        for (auto& p : kv) if (p.first == k) return true;
        return false;
    }
    std::string get(const char* k) const {
        for (auto& p : kv) if (p.first == k) return p.second;
        return {};
    }
};

Form parseForm(const std::string& body) {
    Form f;
    size_t pos = 0;
    while (pos <= body.size()) {
        size_t amp = body.find('&', pos);
        if (amp == std::string::npos) amp = body.size();
        std::string part = body.substr(pos, amp - pos);
        if (!part.empty()) {
            size_t eq = part.find('=');
            if (eq == std::string::npos) f.kv.emplace_back(urlDecode(part), "");
            else f.kv.emplace_back(urlDecode(part.substr(0, eq)), urlDecode(part.substr(eq + 1)));
        }
        pos = amp + 1;
    }
    return f;
}

// The server handles one request at a time: a client that stops sending in the middle of a body (cable pulled,
// browser closed without FIN) would block the web UI for ever. After this many receive timeouts in a row
// (recv_wait_timeout, 10 s each) the request is given up.
constexpr int MAX_RECV_TIMEOUTS = 3;

bool readBody(httpd_req_t* r, std::string& out, size_t max) {
    if (r->content_len > max) return false;
    out.resize(r->content_len);
    size_t got = 0;
    int timeouts = 0;
    while (got < r->content_len) {
        int n = httpd_req_recv(r, &out[got], r->content_len - got);
        if (n == HTTPD_SOCK_ERR_TIMEOUT && ++timeouts < MAX_RECV_TIMEOUTS) continue;
        if (n <= 0) return false;
        timeouts = 0;
        got += n;
    }
    return true;
}

std::string trim(const std::string& s) {
    size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n");
    return a == std::string::npos ? std::string() : s.substr(a, b - a + 1);
}

// ---------------------------------------------------------------- Handler

esp_err_t rootGet(httpd_req_t* r) {
    if (!auth(r)) return ESP_OK;
    const auto& c = cfg::c;
    std::string h = header(true);
    h.reserve(14000);

    // --- Status
    h += "<section id=st><div class=card><div class=ttl>Mesh <span class=pill id=hs>…</span><span class=k id=hm></span></div>"
         "<div class=big><span id=hk>–</span> <small id=hn></small> <small>peers</small></div><div id=hp></div></div>"
         "<div class=grid id=pc></div>"
         "<div class=card style=margin-top:16px><div class=ttl>UDP ports</div><table id=pt></table>"
         "<p class=k id=mx></p></div></section>";

    // --- Settings
    h += "<section id=cf hidden><form method=post action=/save><div class=card><div class=ttl>Network</div>";
    h += "<label>Name / hostname <small>(a-z, 0-9, -)</small></label><input name=name value=\"" + esc(c.name) + "\">";
    h += "<label><input type=checkbox name=dhcp value=1";
    if (c.dhcp) h += " checked";
    h += "> DHCP <small>(nodes should use a static IP or a DHCP reservation)</small></label>";
    h += "<div class=row><div><label>IP</label><input name=ip value=\"" + std::string(ipStr(c.ip).s) + "\"></div>";
    h += "<div><label>Netmask</label><input name=mask value=\"" + std::string(ipStr(c.mask).s) + "\"></div></div>";
    h += "<div class=row><div><label>Gateway (router)</label><input name=gw value=\"" + std::string(ipStr(c.gw).s) + "\"></div>";
    h += "<div><label>DNS</label><input name=dns value=\"" + std::string(ipStr(c.dns).s) + "\"></div></div></div>";

    h += "<div class=card><div class=ttl>Bridge</div>";
    h += "<label>UDP ports this node listens on <small>(comma-separated, max. " + std::to_string(cfg::MAX_PORTS) +
         ", empty = receive only. Packets from other nodes are always sent on their original port)</small></label>"
         "<input name=ports placeholder=\"5555, 5556, 4992\" value=\"" + cfg::portsToString(c) + "\">";
    h += "<label>Mesh TCP port <small>(default " + std::to_string(cfg::DEFAULT_TCP_PORT) +
         ", must be the same on all nodes)</small></label><input name=tcp type=number min=1 max=65535 value=\"" +
         std::to_string(c.tcpPort) + "\">";
    h += "<label>All nodes <small>(one IP per line, own IP may be included, max. " + std::to_string(cfg::MAX_NODES) +
         ")</small></label><textarea name=nodes>" + esc(cfg::nodesToString(c)) + "</textarea>";
    h += "<label>Shared key <small>(empty = unchanged, same on all nodes)</small></label>"
         "<input name=key type=password placeholder=\"••••••\"></div>";

    h += "<div class=card><div class=ttl>Access</div>";
    h += "<label>Admin password <small>(user: admin, empty = unchanged)</small></label><input name=pass type=password>";
    h += "<label><input type=checkbox name=nopass value=1> Remove admin password</label>";
    h += "<button class=btn>Save &amp; restart</button></div></form></section>";

    // --- Update
    const esp_app_desc_t* app = esp_app_get_description();
    const esp_partition_t* run = esp_ota_get_running_partition();
    h += "<section id=fw hidden><div class=card><div class=ttl>Firmware-Update</div>"
         "<p class=k>Running: " + esc(app->version) + " · " + esc(app->date) + " · Partition " + esc(run ? run->label : "?") +
         "</p><label>firmware.bin</label><input type=file id=fwf accept=.bin>"
         "<button type=button class=\"btn o\" onclick=fw()>Upload</button>"
         "<div class=bar id=fwb hidden><div id=fwp></div></div><p class=k id=fwm></p></div>"
         "<div class=card><div class=ttl>Device</div><form method=post action=/reboot>"
         "<button class=\"btn r\">Restart</button></form></div></section>";

    h += "</main>";
    h += STATUS_JS;
    h += FW_JS;
    h += "</body></html>";
    return sendHtml(r, h);
}

esp_err_t saveVerify(httpd_req_t* r) {
    if (!auth(r)) return ESP_OK;
    std::string body;
    if (!readBody(r, body, 4096)) return fail(r, "Form too large or incomplete");
    Form f = parseForm(body);
    cfg::Config t = cfg::c;
    std::string err;

    std::string name = trim(f.get("name"));
    if (!cfg::validName(name)) return fail(r, "Name: 1–23 characters, letters, digits and '-' only");
    memset(t.name, 0, sizeof t.name);
    memcpy(t.name, name.data(), name.size());

    t.dhcp = f.has("dhcp") ? 1 : 0;
    if (!t.dhcp) {
        const char* keys[] = {"ip", "mask", "gw", "dns"};
        uint32_t* dst[] = {&t.ip, &t.mask, &t.gw, &t.dns};
        for (int i = 0; i < 4; i++)
            if (!cfg::parseIp(trim(f.get(keys[i])), *dst[i])) return fail(r, std::string("Invalid address: ") + keys[i]);
    }

    std::string tcp = trim(f.get("tcp"));
    long tp = tcp.empty() ? 0 : strtol(tcp.c_str(), nullptr, 10);
    if (tp < 1 || tp > 65535 || tp == 80) return fail(r, "Invalid TCP port (1–65535, not 80)");
    t.tcpPort = (uint16_t)tp;

    if (!cfg::parsePorts(t, f.get("ports"), err)) return fail(r, err);
    if (!cfg::parseNodes(t, f.get("nodes"), err)) return fail(r, err);

    std::string k = f.get("key");
    if (!k.empty()) {
        if (k.size() > 32) return fail(r, "Key: max. 32 characters");
        memset(t.key, 0, sizeof t.key);
        memcpy(t.key, k.data(), k.size());
    }
    if (f.has("nopass")) {
        memset(t.adminPass, 0, sizeof t.adminPass);
    } else {
        std::string pw = f.get("pass");
        if (!pw.empty()) {
            if (pw.size() > 32) return fail(r, "Password: max. 32 characters");
            memset(t.adminPass, 0, sizeof t.adminPass);
            memcpy(t.adminPass, pw.data(), pw.size());
        }
    }

    cfg::c = t;
    if (!cfg::save()) return fail(r, "Saving to flash failed");
    std::string to = t.dhcp ? std::string("/") : "http://" + std::string(ipStr(t.ip).s) + "/";
    page(r, "200 OK", "<p class=ttl>Saved. Restarting …</p><meta http-equiv=refresh content=\"6;url=" + to + "\">");
    scheduleRestart();
    return ESP_OK;
}

esp_err_t statusGet(httpd_req_t* r) {
    if (!auth(r)) return ESP_OK;
    std::string j = bridge::statusJson();
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_send(r, j.data(), j.size());
}

esp_err_t logoGet(httpd_req_t* r) {
    httpd_resp_set_type(r, "image/svg+xml");
    httpd_resp_set_hdr(r, "Cache-Control", "max-age=86400");
    return httpd_resp_send(r, LOGO_FULL_SVG, HTTPD_RESP_USE_STRLEN);
}

esp_err_t rebootPost(httpd_req_t* r) {
    if (!auth(r)) return ESP_OK;
    page(r, "200 OK", "<p class=ttl>Restarting …</p><meta http-equiv=refresh content=\"6;url=/\">");
    scheduleRestart();
    return ESP_OK;
}

esp_err_t otaFail(httpd_req_t* r, const char* msg) {
    httpd_resp_set_status(r, "400 Bad Request");
    httpd_resp_sendstr(r, msg);
    return ESP_OK;
}

// Raw .bin in the body -> next OTA partition. esp_ota_end() verifies the checksum.
esp_err_t updatePost(httpd_req_t* r) {
    if (!auth(r)) return ESP_OK;
    const esp_partition_t* part = esp_ota_get_next_update_partition(nullptr);
    if (!part) return otaFail(r, "No OTA partition found");
    if (r->content_len < 1024 || r->content_len > part->size) return otaFail(r, "Invalid file size");

    esp_ota_handle_t ota;
    if (esp_ota_begin(part, OTA_WITH_SEQUENTIAL_WRITES, &ota) != ESP_OK) return otaFail(r, "OTA start failed");
    std::unique_ptr<char[]> buf(new char[4096]);
    size_t left = r->content_len;
    bool first = true;
    int timeouts = 0;
    while (left) {
        int n = httpd_req_recv(r, buf.get(), std::min(left, (size_t)4096));
        if (n == HTTPD_SOCK_ERR_TIMEOUT && ++timeouts < MAX_RECV_TIMEOUTS) continue;
        if (n <= 0) { esp_ota_abort(ota); return ESP_FAIL; }
        timeouts = 0;
        if (first) {
            first = false;
            if ((uint8_t)buf[0] != 0xE9) { esp_ota_abort(ota); return otaFail(r, "Not an ESP32 firmware (.bin)"); }
        }
        if (esp_ota_write(ota, buf.get(), n) != ESP_OK) { esp_ota_abort(ota); return otaFail(r, "Flash write error"); }
        left -= n;
    }
    if (esp_ota_end(ota) != ESP_OK) return otaFail(r, "Invalid firmware (checksum)");
    if (esp_ota_set_boot_partition(part) != ESP_OK) return otaFail(r, "Could not set boot partition");
    LOGI(TAG, "Update written to %s, restarting", part->label);
    httpd_resp_sendstr(r, "OK");
    scheduleRestart();
    return ESP_OK;
}

void reg(httpd_handle_t s, const char* uri, httpd_method_t m, esp_err_t (*fn)(httpd_req_t*)) {
    httpd_uri_t u{};
    u.uri = uri;
    u.method = m;
    u.handler = fn;
    httpd_register_uri_handler(s, &u);
}

} // namespace

void begin() {
    httpd_config_t c = HTTPD_DEFAULT_CONFIG();
    c.server_port = 80;
    c.max_open_sockets = 4;
    c.lru_purge_enable = true;
    c.stack_size = 8192;
    c.core_id = 0;                 // core 1 belongs to the bridge
    c.max_uri_handlers = 8;
    c.recv_wait_timeout = 10;
    httpd_handle_t s = nullptr;
    if (httpd_start(&s, &c) != ESP_OK) { LOGW(TAG, "Web server failed to start"); return; }
    reg(s, "/", HTTP_GET, rootGet);
    reg(s, "/save", HTTP_POST, saveVerify);
    reg(s, "/status.json", HTTP_GET, statusGet);
    reg(s, "/logo.svg", HTTP_GET, logoGet);
    reg(s, "/reboot", HTTP_POST, rebootPost);
    reg(s, "/update", HTTP_POST, updatePost);
}

} // namespace web
