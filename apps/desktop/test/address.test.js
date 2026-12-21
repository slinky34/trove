"use strict";
const test = require("node:test"), assert = require("node:assert"), { parseAddress, isServer } = require("../src/address");
test("addresses", () => {
  for (const [typed, want] of [["192.168.1.10:11881", "http://192.168.1.10:11881/"], ["trove.example.com", "https://trove.example.com/"], ["nas.local:11881/", "http://nas.local:11881/"], ["tower:11881", "http://tower:11881/"],
    ["https://home.example.com/trove/", "https://home.example.com/trove/"], ["http://x.test/api/v1/", "http://x.test/"], ["", null], ["two words", null], ["file:///etc/passwd", null], ["javascript:alert(1)", null], ["https://me:pw@x.test", null], [undefined, null]])
    assert.equal(parseAddress(typed), want, String(typed));
});
test("only the server's own pages count as the server", () => {
  const s = "https://home.example.com/trove/";
  assert.ok(isServer("https://home.example.com/trove", s)); assert.ok(isServer("https://home.example.com/trove/item/3?x=1", s));
  for (const u of ["https://home.example.com/troves", "https://home.example.com/", "http://home.example.com/trove/", "https://home.example.com.evil.test/trove/", "not a url"]) assert.ok(!isServer(u, s), u);
});
