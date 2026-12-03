#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
API 模式批量 SMTP RCPT 探测
输入：邮箱列表文件（每行一个）
输出：JSON 结果文件 [{"email":..., "status":..., "detail":...}, ...]

status 语义：
  exists    邮箱存在（RCPT 返回 250）
  not_exist 邮箱不存在（550/551）—— 即"空号"
  unknown   对方拒绝/限速（4xx 等），无法确认
  invalid   域名无 MX / 格式错误
  unchecked 连接失败，未探测
只用公开/自有地址作样本，不涉及真实用户数据。
"""
import json
import smtplib
import sys
import time
from collections import defaultdict

try:
    import dns.resolver
except ImportError:
    print('need dnspython: pip install dnspython', file=sys.stderr)
    raise SystemExit(1)

FROM_ADDR = 'verify@example.com'
TIMEOUT = 12
RATE = 2
MX_CACHE = {}


def get_mx(domain):
    if domain in MX_CACHE:
        return MX_CACHE[domain]
    try:
        ans = dns.resolver.resolve(domain, 'MX', lifetime=10)
        mxs = sorted((r.preference, str(r.exchange).rstrip('.')) for r in ans)
    except Exception:
        mxs = []
    MX_CACHE[domain] = mxs
    return mxs


def verdict(code):
    if code == 250:
        return 'exists'
    if code in (550, 551):
        return 'not_exist'
    if 400 <= code < 500:
        return 'unknown'
    return 'unknown'


def main():
    if len(sys.argv) < 3:
        print('usage: api_probe.py <in-file> <out-json>', file=sys.stderr)
        raise SystemExit(2)
    infile, outfile = sys.argv[1], sys.argv[2]
    emails = [l.strip() for l in open(infile, encoding='utf-8') if l.strip()][:100]

    results = []
    by_domain = defaultdict(list)
    for em in emails:
        if '@' in em:
            by_domain[em.rsplit('@', 1)[1]].append(em)
        else:
            results.append({'email': em, 'status': 'invalid', 'detail': 'bad format'})

    for domain, batch in by_domain.items():
        mxs = get_mx(domain)
        if not mxs:
            for em in batch:
                results.append({'email': em, 'status': 'invalid', 'detail': 'no MX record'})
            continue
        host = mxs[0][1]
        try:
            smtp = smtplib.SMTP(timeout=TIMEOUT)
            smtp.connect(host, 25)
            smtp.helo('verify.local')
            smtp.mail(FROM_ADDR)
        except Exception as e:
            for em in batch:
                results.append({'email': em, 'status': 'unchecked', 'detail': 'connect fail: ' + str(e)[:40]})
            continue

        idx = 0
        for idx, em in enumerate(batch):
            try:
                code, msg = smtp.rcpt(em)
                text = msg.decode('utf-8', 'replace') if isinstance(msg, bytes) else str(msg)
                results.append({'email': em, 'status': verdict(code), 'detail': '%d %s' % (code, text[:50])})
            except Exception as e:
                results.append({'email': em, 'status': 'unchecked', 'detail': str(e)[:50]})
                # 连接断开：剩余邮箱也要有结果，不能丢弃
                for rest in batch[idx + 1:]:
                    results.append({'email': rest, 'status': 'unchecked', 'detail': 'connection lost'})
                try:
                    smtp.quit()
                except Exception:
                    pass
                break
            time.sleep(1.0 / RATE)
        else:
            try:
                smtp.quit()
            except Exception:
                pass

    json.dump(results, open(outfile, 'w', encoding='utf-8'), ensure_ascii=False)
    counts = {}
    for r in results:
        counts[r['status']] = counts.get(r['status'], 0) + 1
    print('probed %d emails: %s' % (len(results), counts))


if __name__ == '__main__':
    main()
