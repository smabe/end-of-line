# Good and Bad Tests

## Good Tests

**Integration-style**: Test through real interfaces, not mocks of internal parts.

```typescript
// GOOD: Tests observable behavior
test("user can checkout with valid cart", async () => {
  const cart = createCart();
  cart.add(product);
  const result = await checkout(cart, paymentMethod);
  expect(result.status).toBe("confirmed");
});
```

Characteristics:

- Tests behavior users/callers care about
- Exercises the behavior through the seam it belongs to, whatever that seam's
  access modifier is — see the seam rule in [SKILL.md](SKILL.md)
- Survives internal refactors
- Describes WHAT, not HOW
- One logical assertion per test

## Bad Tests

**Implementation-detail tests**: Coupled to internal structure.

```typescript
// BAD: Tests implementation details
test("checkout calls paymentService.process", async () => {
  const mockPayment = jest.mock(paymentService);
  await checkout(cart, payment);
  expect(mockPayment.process).toHaveBeenCalledWith(cart.total);
});
```

Red flags:

- Mocking internal collaborators
- Testing private methods
- Asserting on call counts/order
- Test breaks when refactoring without behavior change
- Test name describes HOW not WHAT
- Verifying through external means instead of interface

```typescript
// BAD: Bypasses interface to verify
test("createUser saves to database", async () => {
  await createUser({ name: "Alice" });
  const row = await db.query("SELECT * FROM users WHERE name = ?", ["Alice"]);
  expect(row).toBeDefined();
});

// GOOD: Verifies through interface
test("createUser makes user retrievable", async () => {
  const user = await createUser({ name: "Alice" });
  const retrieved = await getUser(user.id);
  expect(retrieved.name).toBe("Alice");
});
```

**Tautological tests**: Expected value restates the implementation, so the test passes by construction.

```typescript
// BAD: Expected value is recomputed the way the code computes it
test("calculateTotal sums line items", () => {
  const items = [{ price: 10 }, { price: 5 }];
  const expected = items.reduce((sum, i) => sum + i.price, 0);
  expect(calculateTotal(items)).toBe(expected);
});

// GOOD: Expected value is an independent, known literal
test("calculateTotal sums line items", () => {
  expect(calculateTotal([{ price: 10 }, { price: 5 }])).toBe(15);
});
```

## Evidence that a test rejects a fault

The claim "test T rejects fault F" needs T's own assertion failing because of
F, then T passing on correct code. The rules are under Claims that a test
rejects a fault in [SKILL.md](SKILL.md).

**GOOD: a genuine red, reused.** The claim is that checkout refuses an expired
card, and the loop already recorded this pair:

```text
red, before the implementation existed:
  ✗ checkout declines an expired card: expected "declined", received "confirmed"
green, after the minimal implementation:
  ✓ checkout declines an expired card
```

The fault the claim names, confirming an expired card, is exactly the absence
that red observed. Cite the pair. A mutation that re-breaks the check would
only repeat it.

**BAD: green, but insensitive to the fault it was offered for.**

```typescript
// Offered as proof that a failed save leaves the in-memory notes unchanged.
test("saving a note makes it readable", async () => {
  await store.save(note);
  expect(store.notes).toContain(note);
});
```

The save never fails in this test, so it passes whether memory is updated
before or after the save. Its green run supports "a saved note is readable" and
nothing about failed saves. Supporting the claim needs a fixture whose save
fails, an assertion that the notes are unchanged afterwards, and evidence that
the assertion fails when the update is moved ahead of the save.

**BAD: a mutation that failed for another reason.** To show that tests catch
memory being updated before the save, one mutation moved that update ahead of
the save and also removed the line clearing the deletion tombstone. Two tests
failed, and both asserted on the tombstone. The ordering fault was never
observed on its own, so the run is sensitivity evidence for the tombstone clear
only. Mutate the one fault and read which assertion failed. A compile error,
a crashed harness, or a skipped test is no evidence either.

A mutation of finished code, even a correct one, is sensitivity evidence. It
never shows that the test was written first.
