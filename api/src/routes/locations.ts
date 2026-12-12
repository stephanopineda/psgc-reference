import { Hono } from "hono";
import type { Bindings } from "../config/env";
import { ApiError } from "../domain/errors";
import { success } from "../http/responses";
import { HierarchyRepository } from "../repositories/d1/hierarchyRepository";
import { ReleaseRepository } from "../repositories/d1/releaseRepository";

const locations = new Hono<{ Bindings: Bindings }>();

async function resolveRelease(
  db: D1Database,
  queryReleaseIds: string[],
) {
  if (queryReleaseIds.length > 1) {
    throw new ApiError(
      400,
      "INVALID_PARAMETER",
      "release_id must be specified only once.",
    );
  }

  const requestedReleaseId =
    queryReleaseIds[0] !== undefined && queryReleaseIds[0].trim() !== ""
      ? queryReleaseIds[0].trim()
      : undefined;

  const releases = new ReleaseRepository(db);
  const release = requestedReleaseId
    ? await releases.findById(requestedReleaseId)
    : await releases.findLatest();

  if (!release) {
    throw new ApiError(
      404,
      requestedReleaseId ? "RELEASE_NOT_FOUND" : "NO_RELEASES_AVAILABLE",
      requestedReleaseId
        ? "The requested release does not exist."
        : "No PSA releases are available.",
    );
  }

  return release;
}

locations.get("/", async (context) => {
  const release = await resolveRelease(
    context.env.DB,
    context.req.queries("release_id") ?? [],
  );

  const releaseId = release.release_id;

  const rawParentCodes = context.req.queries("parent_code") ?? [];

  if (rawParentCodes.length > 1) {
    throw new ApiError(
      400,
      "INVALID_PARAMETER",
      "parent_code must be specified only once.",
    );
  }

  const rawParentCode = rawParentCodes[0];
  const parentCode =
    rawParentCode !== undefined && rawParentCode.trim() !== ""
      ? rawParentCode.trim()
      : undefined;

  if (parentCode !== undefined && !/^[0-9]{10}$/.test(parentCode)) {
    throw new ApiError(
      400,
      "INVALID_PSGC_CODE",
      "parent_code must contain exactly 10 digits.",
    );
  }

  const repository = new HierarchyRepository(context.env.DB);

  await repository.assertPublished(
    releaseId,
    release.record_count,
    release.release_seq,
  );

  if (parentCode === undefined) {
    const regions = await repository.listRegions(
      releaseId,
      release.release_seq,
    );

    return success(context, regions, {
      release_id: releaseId,
      publication_date: release.publication_date,
      parent_code: null,
      count: regions.length,
    });
  }

  const parentExists = await repository.parentExists(
    releaseId,
    parentCode,
    release.release_seq,
  );

  if (!parentExists) {
    throw new ApiError(
      404,
      "LOCATION_NOT_FOUND",
      "The parent PSGC code does not exist in the selected release.",
    );
  }

  const children = await repository.listChildren(
    releaseId,
    parentCode,
    release.release_seq,
  );

  return success(context, children, {
    release_id: releaseId,
    publication_date: release.publication_date,
    parent_code: parentCode,
    count: children.length,
  });
});

locations.get("/:psgcCode", async (context) => {
  const release = await resolveRelease(
    context.env.DB,
    context.req.queries("release_id") ?? [],
  );

  const releaseId = release.release_id;
  const psgcCode = context.req.param("psgcCode");

  if (!/^[0-9]{10}$/.test(psgcCode)) {
    throw new ApiError(
      400,
      "INVALID_PSGC_CODE",
      "psgc_code must contain exactly 10 digits.",
    );
  }

  const repository = new HierarchyRepository(context.env.DB);

  await repository.assertPublished(
    releaseId,
    release.record_count,
    release.release_seq,
  );

  const result = await repository.findWithAncestors(
    releaseId,
    psgcCode,
    release.release_seq,
  );

  if (!result) {
    throw new ApiError(
      404,
      "LOCATION_NOT_FOUND",
      "The PSGC code does not exist in the selected release.",
    );
  }

  return success(
    context,
    {
      ...result.location,
      ancestors: result.ancestors,
    },
    {
      release_id: releaseId,
      publication_date: release.publication_date,
    },
  );
});

export default locations;
