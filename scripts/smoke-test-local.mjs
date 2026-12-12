const baseUrl = (
  process.env.PSGC_API_URL ?? "http://127.0.0.1:8787"
).replace(/\/$/, "");

let passed = 0;

async function check(name, path, verify) {
  const response = await fetch(`${baseUrl}${path}`);
  let body;

  try {
    body = await response.json();
  } catch {
    throw new Error(`${name}: response was not valid JSON`);
  }

  if (!response.ok) {
    throw new Error(
      `${name}: HTTP ${response.status}: ${JSON.stringify(body)}`,
    );
  }

  await verify(body, response);
  passed += 1;
  console.log(`PASS ${name}`);
}

function assert(condition, message) {
  if (!condition) {
    throw new Error(message);
  }
}

await check("database health", "/healthz", (body) => {
  assert(body.data?.status === "ok", "API health is not ok");
  assert(body.data?.database === "ok", "Database health is not ok");
});

await check("release list", "/v1/releases", (body) => {
  assert(body.data?.length === 4, "Expected four releases");
  assert(body.meta?.count === 4, "Incorrect release count");
  assert(
    body.data[0]?.release_id === "2026-Q3",
    "Unexpected newest release",
  );
});

await check("release detail", "/v1/releases/2026-Q3", (body) => {
  assert(body.data?.record_count === 43768, "Incorrect record count");
  const findings = body.data?.validation_findings ?? [];
  const warning = findings.find((item) => item.severity === "WARNING");
  const review = findings.find((item) => item.severity === "REVIEW");

  assert(warning?.count === 84, "Expected 84 warnings");
  assert(review?.count === 1, "Expected one review finding");
});

await check(
  "release-scoped published regions and PSGC ordering",
  "/v1/releases/2026-Q3/locations",
  (body) => {
    const codes = body.data?.map((item) => item.psgc_code) ?? [];

    assert(codes.length === 18, "Expected 18 regions");
    assert(body.meta?.release_id === "2026-Q3", "Incorrect release ID");
    assert(
      body.meta?.publication_date === "2026-09-30",
      "Incorrect publication date",
    );
    assert(body.meta?.parent_code === null, "Expected region-level results");
    assert(body.meta?.count === 18, "Incorrect region count");
    assert(codes[0] === "0100000000", "Unexpected first PSGC code");
    assert(codes[17] === "1900000000", "Unexpected last PSGC code");
    assert(
      codes.every((code, index) => index === 0 || codes[index - 1] < code),
      "Regions are not ordered by ascending PSGC code",
    );
  },
);

await check("latest published locations", "/v1/locations", (body) => {
  assert(body.meta?.release_id === "2026-Q3", "Latest endpoint selected wrong release");
  assert(body.meta?.publication_date === "2026-09-30", "Incorrect publication date");
  assert(body.data?.length === 18, "Expected 18 regions");
});

await check(
  "unified locations endpoint with empty parent_code and explicit release_id",
  "/v1/locations?parent_code=&release_id=2026-Q3",
  (body) => {
    assert(body.meta?.release_id === "2026-Q3", "Incorrect release ID");
    assert(body.meta?.parent_code === null, "Expected region-level results");
    assert(body.data?.length === 18, "Expected 18 regions");
  },
);

await check(
  "unified locations endpoint with parent_code and release_id",
  "/v1/locations?parent_code=0900000000&release_id=2026-Q3",
  (body) => {
    assert(body.meta?.release_id === "2026-Q3", "Incorrect release ID");
    assert(body.meta?.parent_code === "0900000000", "Incorrect parent code");
    assert(body.meta?.count === 6, "Expected six immediate children");
  },
);

await check(
  "Region IX immediate children and PSGC ordering",
  "/v1/releases/2026-Q3/locations?parent_code=0900000000",
  (body) => {
    const codes = body.data?.map((item) => item.psgc_code) ?? [];
    const expectedCodes = [
      "0906600000",
      "0907200000",
      "0907300000",
      "0908300000",
      "0931700000",
      "0990100000",
    ];

    assert(
      JSON.stringify(codes) === JSON.stringify(expectedCodes),
      "Unexpected Region IX children or PSGC-code ordering",
    );
    assert(body.meta?.parent_code === "0900000000", "Incorrect parent code");
    assert(body.meta?.count === 6, "Expected six immediate children");
  },
);

const invalidParent = await fetch(
  `${baseUrl}/v1/releases/2026-Q3/locations?parent_code=123`,
);
const invalidParentBody = await invalidParent.json();

assert(invalidParent.status === 400, "Expected HTTP 400 for invalid PSGC code");
assert(
  invalidParentBody.error?.code === "INVALID_PSGC_CODE",
  "Unexpected invalid-PSGC-code error",
);
passed += 1;
console.log("PASS invalid parent PSGC code");

const missingParent = await fetch(
  `${baseUrl}/v1/releases/2026-Q3/locations?parent_code=9999999999`,
);
const missingParentBody = await missingParent.json();

assert(missingParent.status === 404, "Expected HTTP 404 for nonexistent parent");
assert(
  missingParentBody.error?.code === "LOCATION_NOT_FOUND",
  "Unexpected missing-location error",
);
passed += 1;
console.log("PASS nonexistent parent location");

await check(
  "geographic levels",
  "/v1/geographic-levels?release_id=2026-Q3",
  (body) => {
    assert(body.data?.length === 6, "Expected six classified levels");
    assert(
      body.meta?.unclassified_record_count === 2,
      "Expected two unclassified records",
    );
  },
);

await check(
  "record search and pagination",
  "/v1/records?release_id=2026-Q3&q=Isabela&page=1&page_size=5",
  (body) => {
    assert(body.data?.length === 5, "Expected five records on page one");
    assert(body.meta?.total === 7, "Expected seven matching records");
    assert(body.meta?.total_pages === 2, "Expected two pages");
  },
);

await check(
  "record detail lookup",
  "/v1/records/0990100000?release_id=2026-Q3",
  (body) => {
    assert(
      body.data?.psgc_code === "0990100000",
      "Unexpected PSGC code",
    );
    assert(
      body.data?.name === "City of Isabela (Not a Province)",
      "Unexpected record name",
    );
    assert(
      body.data?.population === null,
      "Expected null normalized population value",
    );
  },
);

const missingRelease = await fetch(`${baseUrl}/v1/records`);
const missingBody = await missingRelease.json();

assert(missingRelease.status === 400, "Expected HTTP 400 without release_id");
assert(
  missingBody.error?.code === "RELEASE_REQUIRED",
  "Unexpected missing-release error code",
);
passed += 1;
console.log("PASS explicit release requirement");

console.log(`\n${passed} integration checks passed.`);
