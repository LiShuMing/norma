/**
 * Typed error hierarchy for Norma TypeScript primitives.
 */

export class NormaError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "NormaError";
  }
}

export class ContractValidationError extends NormaError {
  constructor(message: string) {
    super(message);
    this.name = "ContractValidationError";
  }
}

export class VectorValidationError extends NormaError {
  constructor(message: string) {
    super(message);
    this.name = "VectorValidationError";
  }
}

export class GuardrailViolationError extends NormaError {
  constructor(message: string) {
    super(message);
    this.name = "GuardrailViolationError";
  }
}

export class CircuitOpenError extends NormaError {
  constructor(message: string) {
    super(message);
    this.name = "CircuitOpenError";
  }
}

export class BlobCorruptionError extends NormaError {
  constructor(message: string) {
    super(message);
    this.name = "BlobCorruptionError";
  }
}

export class EnvelopeError extends NormaError {
  constructor(message: string) {
    super(message);
    this.name = "EnvelopeError";
  }
}
