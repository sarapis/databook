{{-- The address search of the districts, schools and projects pages (one copy). NYC Planning's
     GeoSearch finds the address and its building (BIN); Databook's api answers its districts
     (/get/building/{bin}/districts: PLUTO's, and the state and federal ones from NYC Open Data).
     No key: it replaced NYC Geoclient, whose key prod never had (2026-11-09: every search failed).
     dbAddressLookup(text, ok, notFound) calls ok(r) with Geoclient's field names, so each page's
     popup reads as before; a district that could not be read is ''. --}}
<script>
window.dbAddressLookup = function (text, ok, notFound) {
    var API = @json(\App\Custom\DatabookAPI::url('/get/building/'));
    // the street as every page and map shows an address: ONE rule, js/db-display-case.js (owner, 2026-12-04)
    var tc = function (s) { s = String(s || ''); return window.DBDisplayCase ? window.DBDisplayCase.address(s) : s; };
    fetch('https://geosearch.planninglabs.nyc/v2/search?size=1&text=' + encodeURIComponent(text))
        .then(function (resp) { return resp.json(); })
        .then(function (d) {
            var f = d && d.features && d.features[0];
            var p = f && f.properties, pad = (p && p.addendum && p.addendum.pad) || {};
            if (!p || !p.housenumber || !/^[1-5]\d{6}$/.test(pad.bin || '')) throw new Error('not found');
            var c = f.geometry.coordinates;
            return fetch(API + pad.bin + '/districts?lng=' + c[0] + '&lat=' + c[1])
                .then(function (resp) { return resp.json(); })
                .then(function (a) {
                    var ds = (a && a.districts) || {}, v = function (k) { return ds[k] == null ? '' : String(ds[k]); };
                    ok({houseNumber: p.housenumber, firstStreetNameNormalized: tc(p.street), uspsPreferredCityName: p.borough,
                        bbl: (a && a.bbl) || pad.bbl || '', buildingIdentificationNumber: pad.bin,
                        communityDistrict: v('cd'), cityCouncilDistrict: v('cc'), communitySchoolDistrict: v('sd'),
                        zipCode: v('zipcode') || p.postalcode || '', electionDistrict: v('election'),
                        assemblyDistrict: v('assembly'), stateSenatorialDistrict: v('state_senate'),
                        congressionalDistrict: v('congressional'), policePrecinct: v('police'),
                        sanitationDistrict: v('sanitation'), fireCompany: v('fire_company'), healthCenterDistrict: v('health'),
                        latitude: (a && a.lat != null) ? a.lat : c[1], longitude: (a && a.lng != null) ? a.lng : c[0]});
                });
        })
        .catch(function () { notFound(); });
};
</script>
