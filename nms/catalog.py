"""Katalog menu RouterOS v6, yang tidak punya /console/inspect.

Format baris:  <tanda> <menu> : <field> ; <perintah khusus>
Tanda: + bisa ditambah, * daftar tanpa tambah, = pengaturan tunggal, - hanya baca.
Field yang tidak tercantum tetap bisa diisi lewat "Field lain" di formulir.
"""

_TEXT = """
* interface : name mtu l2mtu comment disabled ; monitor-traffic reset-counters
+ interface bridge : name mtu arp admin-mac auto-mac ageing-time protocol-mode priority vlan-filtering pvid igmp-snooping dhcp-snooping fast-forward comment disabled ; monitor
+ interface bridge port : bridge interface pvid frame-types ingress-filtering horizon edge point-to-point priority path-cost hw trusted comment disabled ; monitor
+ interface bridge vlan : bridge vlan-ids tagged untagged comment disabled
- interface bridge host :
= interface bridge settings : use-ip-firewall use-ip-firewall-for-vlan use-ip-firewall-for-pppoe allow-fast-path
+ interface bridge filter : chain action in-interface out-interface mac-protocol src-mac-address dst-mac-address src-address dst-address ip-protocol src-port dst-port jump-target new-packet-mark log log-prefix comment disabled ; reset-counters
+ interface bridge nat : chain action in-interface out-interface src-mac-address dst-mac-address to-src-mac-address to-dst-mac-address comment disabled
+ interface bridge msti : bridge identifier priority vlan-mapping comment disabled
* interface ethernet : name mtu l2mtu mac-address arp auto-negotiation advertise speed full-duplex rx-flow-control tx-flow-control bandwidth loop-protect poe-out comment disabled ; monitor reset-mac-address reset-counters blink
* interface ethernet switch : name mirror-source mirror-target
+ interface ethernet switch vlan : switch vlan-id ports independent-learning comment disabled
* interface ethernet switch port : vlan-mode vlan-header default-vlan-id
+ interface ethernet switch rule : switch ports src-address dst-address protocol src-port dst-port vlan-id new-dst-ports mirror copy-to-cpu redirect-to-cpu comment disabled
- interface ethernet switch host :
* interface ethernet poe : name poe-out poe-priority ; monitor
+ interface vlan : name vlan-id interface mtu arp use-service-tag comment disabled
+ interface bonding : name slaves mode primary link-monitoring lacp-rate transmit-hash-policy arp-ip-targets mtu comment disabled ; monitor
+ interface vrrp : name interface vrid priority interval preemption-mode authentication password version v3-protocol on-master on-backup comment disabled
+ interface eoip : name remote-address local-address tunnel-id mtu mac-address arp ipsec-secret keepalive dont-fragment allow-fast-path comment disabled
+ interface gre : name remote-address local-address mtu ipsec-secret keepalive dont-fragment allow-fast-path comment disabled
+ interface ipip : name remote-address local-address mtu ipsec-secret keepalive dont-fragment allow-fast-path comment disabled
+ interface 6to4 : name remote-address local-address mtu comment disabled
+ interface list : name include exclude comment
+ interface list member : list interface comment disabled
+ interface pppoe-client : name interface user password service-name ac-name profile add-default-route default-route-distance use-peer-dns allow dial-on-demand max-mtu max-mru comment disabled ; monitor
+ interface pppoe-server : name service user comment disabled
+ interface pppoe-server server : service-name interface default-profile authentication max-mtu max-mru one-session-per-host max-sessions keepalive-timeout disabled
+ interface pptp-client : name connect-to user password profile add-default-route allow comment disabled ; monitor
+ interface pptp-server : name user comment disabled
= interface pptp-server server : enabled default-profile authentication max-mtu max-mru keepalive-timeout
+ interface l2tp-client : name connect-to user password profile add-default-route use-ipsec ipsec-secret allow comment disabled ; monitor
+ interface l2tp-server : name user comment disabled
= interface l2tp-server server : enabled default-profile authentication use-ipsec ipsec-secret max-mtu max-mru
+ interface sstp-client : name connect-to user password profile certificate verify-server-certificate add-default-route comment disabled ; monitor
+ interface sstp-server : name user comment disabled
= interface sstp-server server : enabled port default-profile authentication certificate verify-client-certificate
+ interface ovpn-client : name connect-to port mode user password profile certificate auth cipher add-default-route comment disabled ; monitor
+ interface ovpn-server : name user comment disabled
= interface ovpn-server server : enabled port mode netmask default-profile certificate require-client-certificate auth cipher
+ interface ppp-client : name port apn pin user password dial-on-demand add-default-route comment disabled ; monitor
* interface lte : name apn-profiles network-mode band pin comment disabled ; info
+ interface lte apn : name apn authentication user password add-default-route use-peer-dns ip-type
+ interface mesh : name mtu arp admin-mac auto-mac comment disabled
+ interface mesh port : mesh interface path-cost comment disabled
+ interface wireless : name mode ssid band frequency channel-width wireless-protocol security-profile country installation tx-power tx-power-mode master-interface hide-ssid default-authentication default-forwarding wps-mode vlan-mode vlan-id distance comment disabled ; monitor scan
+ interface wireless security-profiles : name mode authentication-types unicast-ciphers group-ciphers wpa-pre-shared-key wpa2-pre-shared-key eap-methods tls-mode
+ interface wireless access-list : mac-address interface signal-range authentication forwarding ap-tx-limit client-tx-limit private-passphrase time comment disabled
+ interface wireless connect-list : interface mac-address ssid security-profile connect signal-range comment disabled
* interface wireless registration-table : ; remove
+ interface wireless channels : name frequency width band list
= interface wireless cap : enabled interfaces discovery-interfaces caps-man-addresses certificate bridge
= interface wireless sniffer : channel-time file-name multiple-channels
+ interface wireless wds : name master-interface wds-address comment disabled
= caps-man manager : enabled certificate ca-certificate upgrade-policy package-path
+ caps-man manager interface : interface forbid comment disabled
+ caps-man configuration : name mode ssid country channel security datapath hide-ssid comment
+ caps-man channel : name frequency control-channel-width band extension-channel tx-power
+ caps-man security : name authentication-types encryption group-encryption passphrase
+ caps-man datapath : name bridge local-forwarding client-to-client-forwarding vlan-mode vlan-id
+ caps-man provisioning : radio-mac hw-supported-modes action master-configuration slave-configurations name-format comment disabled
+ caps-man access-list : mac-address interface signal-range action ssid-regexp comment disabled
+ caps-man interface : name master-interface configuration comment disabled ; monitor
- caps-man registration-table :
* caps-man remote-cap : ; provision upgrade
- caps-man radio : ; provision
+ ip address : address network interface comment disabled
+ ip route : dst-address gateway distance scope target-scope check-gateway routing-mark pref-src type comment disabled
+ ip route rule : src-address dst-address routing-mark interface action table comment disabled
+ ip arp : address mac-address interface published comment disabled
+ ip pool : name ranges next-pool comment
- ip pool used :
= ip dns : servers allow-remote-requests max-udp-packet-size query-server-timeout cache-size cache-max-ttl use-doh-server verify-doh-cert
+ ip dns static : name regexp address type cname forward-to mx-exchange text ttl comment disabled
- ip dns cache : ; flush
+ ip dhcp-client : interface add-default-route default-route-distance use-peer-dns use-peer-ntp dhcp-options comment disabled ; release renew
+ ip dhcp-client option : name code value
+ ip dhcp-server : name interface address-pool lease-time authoritative bootp-support add-arp lease-script delay-threshold comment disabled
+ ip dhcp-server network : address gateway netmask dns-server domain ntp-server wins-server dhcp-option boot-file-name next-server comment
+ ip dhcp-server lease : address mac-address client-id server lease-time rate-limit address-lists block-access use-src-mac comment disabled ; make-static check-status
+ ip dhcp-server option : name code value
+ ip dhcp-server option sets : name options
+ ip dhcp-server alert : interface valid-server alert-timeout on-alert comment disabled
= ip dhcp-server config : store-leases-disk accounting
+ ip dhcp-relay : name interface dhcp-server local-address delay-threshold comment disabled
+ ip firewall filter : chain action src-address dst-address src-address-list dst-address-list protocol src-port dst-port port in-interface out-interface in-interface-list out-interface-list connection-state connection-nat-state connection-mark packet-mark layer7-protocol content tcp-flags icmp-options limit dst-limit connection-limit src-mac-address time address-list address-list-timeout reject-with jump-target log log-prefix comment disabled place-before ; move reset-counters reset-counters-all
+ ip firewall nat : chain action src-address dst-address src-address-list dst-address-list protocol src-port dst-port in-interface out-interface in-interface-list out-interface-list to-addresses to-ports connection-mark packet-mark jump-target log log-prefix comment disabled place-before ; move reset-counters reset-counters-all
+ ip firewall mangle : chain action src-address dst-address src-address-list dst-address-list protocol src-port dst-port in-interface out-interface in-interface-list connection-state connection-mark packet-mark routing-mark new-connection-mark new-packet-mark new-routing-mark new-dscp new-mss new-ttl passthrough per-connection-classifier dst-address-type jump-target log log-prefix comment disabled place-before ; move reset-counters reset-counters-all
+ ip firewall raw : chain action src-address dst-address src-address-list dst-address-list protocol src-port dst-port in-interface out-interface in-interface-list address-list address-list-timeout log log-prefix comment disabled place-before ; move reset-counters
+ ip firewall address-list : list address timeout comment disabled
+ ip firewall layer7-protocol : name regexp comment
* ip firewall connection : ; remove
= ip firewall connection tracking : enabled tcp-established-timeout udp-timeout udp-stream-timeout icmp-timeout generic-timeout loose-tcp-tracking
* ip firewall service-port : name ports disabled
+ ip hotspot : name interface address-pool profile addresses-per-mac idle-timeout keepalive-timeout disabled ; setup
+ ip hotspot profile : name hotspot-address dns-name html-directory login-by use-radius rate-limit http-proxy smtp-server split-user-domain
+ ip hotspot user : name password server profile address mac-address limit-uptime limit-bytes-in limit-bytes-out limit-bytes-total routes email comment disabled ; reset-counters
+ ip hotspot user profile : name address-pool rate-limit shared-users session-timeout idle-timeout keepalive-timeout status-autorefresh address-list add-mac-cookie mac-cookie-timeout on-login on-logout transparent-proxy
* ip hotspot active : ; remove
* ip hotspot host : ; remove make-binding
+ ip hotspot ip-binding : mac-address address to-address server type comment disabled
+ ip hotspot walled-garden : action server src-address dst-host dst-port path method comment disabled ; move
+ ip hotspot walled-garden ip : action server src-address dst-address dst-host protocol dst-port comment disabled ; move
* ip hotspot cookie : ; remove
+ ip ipsec peer : name address local-address profile exchange-mode passive send-initial-contact comment disabled
+ ip ipsec identity : peer auth-method secret certificate generate-policy mode-config policy-template-group my-id remote-id username password comment disabled
+ ip ipsec policy : peer tunnel src-address dst-address protocol action level ipsec-protocols proposal template group comment disabled ; move
+ ip ipsec policy group : name comment
+ ip ipsec proposal : name auth-algorithms enc-algorithms lifetime pfs-group comment disabled
+ ip ipsec profile : name hash-algorithm enc-algorithm dh-group lifetime nat-traversal dpd-interval dpd-maximum-failures proposal-check
+ ip ipsec mode-config : name address-pool address-prefix-length responder src-address-list split-include system-dns static-dns
+ ip ipsec user : name password address comment disabled
+ ip ipsec key : name key-size
- ip ipsec active-peers : ; kill-connections
- ip ipsec installed-sa : ; flush
= ip ipsec settings : accounting interim-update xauth-use-radius
- ip ipsec statistics :
- ip neighbor :
= ip neighbor discovery-settings : discover-interface-list protocol
* ip service : name port address certificate tls-version disabled
= ip settings : ip-forward send-redirects accept-source-route accept-redirects secure-redirects rp-filter tcp-syncookies max-neighbor-entries route-cache allow-fast-path icmp-rate-limit
= ip cloud : ddns-enabled ddns-update-interval update-time ; force-update
= ip upnp : enabled allow-disable-external-interface show-dummy-rule
+ ip upnp interfaces : interface type forced-ip disabled
= ip proxy : enabled port src-address anonymous parent-proxy parent-proxy-port cache-administrator max-cache-size cache-on-disk max-client-connections max-server-connections ; clear-cache
+ ip proxy access : action src-address dst-address dst-host dst-port path method redirect-to comment disabled ; move
+ ip proxy cache : action src-address dst-address dst-host dst-port path method comment disabled ; move
+ ip proxy direct : action src-address dst-address dst-host dst-port path method comment disabled ; move
= ip socks : enabled port connection-idle-timeout max-connections version
+ ip socks access : action src-address dst-address src-port dst-port comment disabled ; move
= ip smb : enabled domain comment allow-guests interfaces
+ ip smb shares : name directory comment max-sessions disabled
+ ip smb users : name password read-only disabled
= ip ssh : strong-crypto forwarding-enabled always-allow-password-login host-key-size ; regenerate-host-key
= ip traffic-flow : enabled interfaces cache-entries active-flow-timeout inactive-flow-timeout
+ ip traffic-flow target : dst-address port src-address version v9-template-refresh disabled
= ip tftp settings : max-block-size
+ ip tftp : ip-addresses req-filename real-filename allow read-only allow-rollover comment disabled
+ ipv6 address : address interface from-pool eui-64 advertise no-dad comment disabled
+ ipv6 route : dst-address gateway distance scope target-scope check-gateway type comment disabled
+ ipv6 pool : name prefix prefix-length
+ ipv6 dhcp-client : interface request pool-name pool-prefix-length add-default-route use-peer-dns prefix-hint comment disabled ; release renew
+ ipv6 dhcp-server : name interface address-pool lease-time comment disabled
+ ipv6 dhcp-server binding : address duid iaid server life-time comment disabled ; make-static
+ ipv6 firewall filter : chain action src-address dst-address src-address-list dst-address-list protocol src-port dst-port in-interface out-interface in-interface-list out-interface-list connection-state jump-target reject-with log log-prefix comment disabled place-before ; move reset-counters
+ ipv6 firewall mangle : chain action src-address dst-address protocol src-port dst-port in-interface out-interface new-packet-mark new-connection-mark passthrough comment disabled ; move
+ ipv6 firewall raw : chain action src-address dst-address protocol src-port dst-port in-interface out-interface comment disabled ; move
+ ipv6 firewall address-list : list address timeout comment disabled
- ipv6 firewall connection :
+ ipv6 nd : interface ra-interval ra-lifetime mtu reachable-time managed-address-configuration other-configuration advertise-dns advertise-mac-address hop-limit comment disabled
+ ipv6 nd prefix : prefix interface on-link autonomous valid-lifetime preferred-lifetime comment disabled
- ipv6 neighbor :
= ipv6 settings : forward accept-redirects accept-router-advertisements max-neighbor-entries
+ mpls interface : interface mpls-mtu comment disabled
= mpls ldp : enabled lsr-id transport-address loop-detect
+ mpls ldp interface : interface hello-interval hold-time transport-address comment disabled
- mpls ldp neighbor :
- mpls forwarding-table :
+ ppp profile : name local-address remote-address remote-ipv6-prefix-pool bridge use-mpls use-compression use-encryption only-one change-tcp-mss rate-limit session-timeout idle-timeout address-list incoming-filter outgoing-filter dns-server wins-server parent-queue on-up on-down comment
+ ppp secret : name password service caller-id profile local-address remote-address routes limit-bytes-in limit-bytes-out comment disabled
* ppp active : ; remove
= ppp aaa : use-radius accounting interim-update
+ queue simple : name target dst parent packet-marks priority queue limit-at max-limit burst-limit burst-threshold burst-time time total-max-limit comment disabled place-before ; move reset-counters reset-counters-all
+ queue tree : name parent packet-mark limit-at max-limit burst-limit burst-threshold burst-time priority queue comment disabled ; reset-counters reset-counters-all
+ queue type : name kind pcq-rate pcq-limit pcq-total-limit pcq-classifier pfifo-limit bfifo-limit sfq-perturb sfq-allot red-limit
* queue interface : queue
+ radius : service address secret authentication-port accounting-port timeout called-id domain realm src-address protocol certificate comment disabled ; reset-counters
= radius incoming : accept port
+ routing filter : chain action prefix prefix-length protocol distance set-distance set-in-nexthop set-bgp-local-pref set-bgp-med set-bgp-prepend set-bgp-communities jump-target comment disabled ; move
+ routing bgp instance : name as router-id redistribute-connected redistribute-static redistribute-ospf redistribute-rip redistribute-other-bgp client-to-client-reflection cluster-id routing-table comment disabled
+ routing bgp peer : name instance remote-address remote-as remote-port tcp-md5-key multihop nexthop-choice route-reflect hold-time keepalive-time ttl in-filter out-filter default-originate address-families update-source comment disabled ; refresh refresh-all resend resend-all
+ routing bgp network : network synchronize comment disabled
+ routing bgp aggregate : prefix instance summary-only inherit-attributes include-igp advertise-filter comment disabled
- routing bgp advertisements :
+ routing ospf instance : name router-id distribute-default redistribute-connected redistribute-static redistribute-rip redistribute-bgp redistribute-other-ospf metric-default metric-connected metric-static in-filter out-filter routing-table comment disabled
+ routing ospf area : name area-id instance type default-cost inject-summary-lsas translator-role comment disabled
+ routing ospf area range : area range cost advertise comment disabled
+ routing ospf network : network area comment disabled
+ routing ospf interface : interface cost priority authentication authentication-key authentication-key-id network-type hello-interval dead-interval retransmit-interval transmit-delay passive use-bfd comment disabled
+ routing ospf virtual-link : neighbor-id transit-area authentication authentication-key comment disabled
+ routing ospf nbma-neighbor : address instance poll-interval priority comment disabled
- routing ospf neighbor :
- routing ospf lsa :
- routing ospf route :
= routing rip : distribute-default redistribute-static redistribute-connected redistribute-ospf redistribute-bgp metric-default update-timer timeout-timer garbage-timer
+ routing rip interface : interface receive send authentication authentication-key key-chain in-prefix-list out-prefix-list passive comment disabled
+ routing rip network : network comment disabled
+ routing rip neighbor : address comment disabled
+ routing prefix-lists : chain prefix prefix-length action comment disabled
+ routing bfd interface : interface interval min-rx multiplier comment disabled
- routing bfd neighbor :
= snmp : enabled contact location engine-id trap-target trap-community trap-version trap-generators trap-interfaces src-address
+ snmp community : name addresses security read-access write-access authentication-protocol encryption-protocol authentication-password encryption-password disabled
= system identity : name
= system clock : time date time-zone-name time-zone-autodetect
= system clock manual : time-zone dst-delta dst-start dst-end
= system ntp client : enabled primary-ntp secondary-ntp server-dns-names mode
= system ntp server : enabled broadcast multicast manycast broadcast-addresses
- system resource : ; monitor
- system resource cpu :
- system resource irq :
- system resource pci :
- system resource usb :
* system package : ; enable disable uninstall downgrade
= system package update : channel ; check-for-updates download install
= system routerboard : ; upgrade
= system routerboard settings : auto-upgrade boot-device cpu-frequency silent-boot protected-routerboot reformat-hold-button boot-protocol force-backup-booter
- system health :
- system license :
* system history :
+ system scheduler : name start-date start-time interval on-event policy comment disabled
+ system script : name source policy dont-require-permissions comment ; run
+ system script job : ; remove
+ system script environment : ; remove
+ system logging : topics action prefix disabled
+ system logging action : name target memory-lines memory-stop-on-full disk-file-name disk-lines-per-file disk-file-count remote remote-port src-address bsd-syslog syslog-facility syslog-severity email-to email-start-tls remember
= system note : note show-at-login
* system leds : leds interface type modem-signal-threshold disabled
= system watchdog : watchdog-timer watch-address ping-start-after-boot ping-timeout automatic-supout auto-send-supout send-email-to send-email-from send-smtp-server
+ system ups : name port offline-time min-runtime alarm-setting comment disabled ; monitor
+ system console : port term disabled
* system ports :
= system upgrade mirror : enabled primary-server secondary-server check-interval user
- log :
* file : ; remove
+ tool netwatch : host interval timeout up-script down-script comment disabled
+ tool traffic-monitor : name interface traffic trigger threshold on-event comment disabled
= tool e-mail : address port start-tls from user password ; send
= tool bandwidth-server : enabled authenticate allocate-udp-ports-from max-sessions
+ tool graphing interface : interface allow-address store-on-disk comment disabled
+ tool graphing queue : simple-queue allow-address allow-target store-on-disk comment disabled
+ tool graphing resource : allow-address store-on-disk comment disabled
= tool graphing : store-every page-refresh
= tool mac-server : allowed-interface-list
= tool mac-server mac-winbox : allowed-interface-list
= tool mac-server ping : enabled
= tool romon : enabled id secrets
+ tool romon port : interface forbid cost secrets comment disabled
= tool sniffer : file-name file-limit memory-limit only-headers streaming-enabled streaming-server filter-interface filter-ip-address filter-mac-address filter-ip-protocol filter-port filter-direction filter-stream ; start stop save
- tool sniffer packet :
- tool sniffer host :
- tool sniffer connection :
= tool sms : port receive-enabled allowed-number secret channel ; send
+ user : name group password address comment disabled
+ user group : name policy skin comment
- user active :
= user aaa : use-radius accounting interim-update default-group exclude-groups
* user ssh-keys : ; remove
= port firmware : directory ignore-directip-modem
* port : name baud-rate data-bits parity stop-bits flow-control
+ certificate : name common-name subject-alt-name country state locality organization unit key-size days-valid key-usage trusted ; sign import export-certificate issued-revoke
= certificate settings : crl-download crl-use crl-store
+ special-login : user port channel disabled
+ metarouter : name memory-size disk-size comment disabled
+ partitions : name fallback-to ; activate copy-to save-config-to
* disk : name ; format-drive eject-drive
"""

# Perintah di tingkat atas yang berguna di luar menu.
ROOT_COMMANDS = {"/system": ["reboot", "shutdown", "reset-configuration", "sup-output"],
                 "/system/backup": ["save", "load"], "/tool": ["wol", "fetch", "ping-speed", "ip-scan"]}
COMMAND_ARGS = {"wol": ["mac", "interface"], "fetch": ["url", "mode", "dst-path", "user", "password"],
                "reset-configuration": ["no-defaults", "skip-backup", "keep-users", "run-after-reset"],
                "save": ["name", "password", "dont-encrypt"], "load": ["name", "password"],
                "ip-scan": ["interface", "address-range", "duration"], "ping-speed": ["address", "duration"],
                "sup-output": ["name"], "sign": ["ca", "name", "ca-crl-host"], "monitor": ["once", "duration"],
                "monitor-traffic": ["once", "duration"], "info": ["once", "duration"], "scan": ["duration", "background"],
                "send": ["to", "subject", "body", "cc", "file"], "import": ["file-name", "passphrase"],
                "export-certificate": ["export-passphrase", "type", "file-name"], "make-static": [], "renew": []}


def _parse():
    menus = {}
    for line in _TEXT.strip().splitlines():
        mark, rest = line[0], line[2:]
        path, _, spec = rest.partition(":")
        fields, _, cmds = spec.partition(";")
        menus["/" + "/".join(path.split())] = {"kind": mark, "fields": fields.split(), "cmds": cmds.split()}
    return menus


MENUS = _parse()


def node(path):
    """Anak menu dan perintah untuk `path` ('' untuk akar)."""
    prefix = path + "/"
    dirs = sorted({p[len(prefix):].split("/")[0] for p in [*MENUS, *ROOT_COMMANDS] if p.startswith(prefix)})
    m = MENUS.get(path)
    cmds = list(ROOT_COMMANDS.get(path, []))
    if m:
        cmds += ["print"] + {"+": ["add", "set", "remove"], "*": ["set"], "=": ["set"], "-": []}[m["kind"]] + m["cmds"]
        if m["kind"] in "+*" and "disabled" in m["fields"]:
            cmds += ["enable", "disable"]
    return dirs, list(dict.fromkeys(cmds))


def arguments(path, command):
    if command in ("add", "set"):
        names = MENUS.get(path, {}).get("fields", [])
        return [n for n in names if command == "add" or n != "place-before"]
    return COMMAND_ARGS.get(command, [])
