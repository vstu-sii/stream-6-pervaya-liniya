import type { AactConfig } from "aact";

const config: AactConfig = {
  source: {
    type: "plantuml",
    path: "./docs/architecture/containers.puml",
  },
  rules: {
    acl: true,
    acyclic: true,
    apiGateway: true,
    crud: true,
    dbPerService: true,
    cohesion: true,
    commonReuse: true,
  },
};

export default config;
