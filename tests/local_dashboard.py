"""Opt-in HTTP checks of the running, managed macOS viewer. No setup secret."""
from http.client import HTTPConnection

HOST = '127.0.0.1:49364'
ALIAS = 'localhost:49364'
HEADERS = {'Sec-Fetch-Site':'same-origin','X-CCC-View':'local'}


def expect(host, route, headers, status):
    client = HTTPConnection('127.0.0.1',49364,timeout=10)
    try:
        client.request('GET',route,headers={'Host':host,**headers})
        with client.getresponse() as response:
            assert response.status==status, (host,route,response.status)
            assert not response.getheader('Access-Control-Allow-Origin')
            assert not response.getheader('X-CCC-Resume')
            if route=='/events' and status==200:
                assert response.readline().startswith(b'id: ')
                assert response.readline().startswith(b'data: ')
    finally:
        client.close()


def verify():
    for host in (HOST,ALIAS):
        expect(host,'/',{},200)
        expect(host,'/events',HEADERS,200)
        expect(host,'/events',{},403)
        expect(host,'/events',{'X-CCC-View':'local'},403)
        expect(host,'/events',{'Sec-Fetch-Site':'same-origin'},403)
        expect(host,'/events',{**HEADERS,'Sec-Fetch-Site':'cross-site'},403)
        expect(host,'/events',{**HEADERS,'Origin':'http://example.invalid'},403)
        expect(host,'/events',{**HEADERS,'Authorization':'Bearer invalid'},403)
        expect(host,'/accounts/reveal',HEADERS,403)
    expect('localhost.example:49364','/events',HEADERS,403)
    expect('localhost:9000','/events',HEADERS,403)
    expect(HOST,'/events',{**HEADERS,'Origin':'http://'+ALIAS},403)
    print('PASS both plain loopback hosts and negative access cases')


if __name__=='__main__':
    verify()
