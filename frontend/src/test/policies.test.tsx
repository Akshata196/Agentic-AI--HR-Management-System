import { describe, expect, it } from "vitest";
import { nameFromFile, validateUpload } from "@/pages/Policies";

describe("policy upload form", () => {
  it("suggests a valid name from the file name", () => {
    expect(nameFromFile("Travel Policy (v2).md")).toBe("travel-policy-v2");
    expect(nameFromFile("WFH.txt")).toBe("wfh");
  });

  it("accepts a good document and explains what is wrong otherwise", () => {
    const doc = "# Pets\n\n## Dogs\nWell-behaved dogs are welcome on Fridays.";
    expect(validateUpload("pet-policy", doc)).toBeNull();
    expect(validateUpload("Pet Policy", doc)).toMatch(/Name/);
    expect(validateUpload("pet-policy", "short")).toMatch(/too short/);
    expect(validateUpload("pet-policy", "x".repeat(200_001))).toMatch(/too large/);
  });
});
