// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Photos de référence pour l'essai de calage sur photos réelles : écart d'échelle entre le travers et le long, mesuré
// par des flèches de rabattement de 6,00 m (en long) et des bandes de passage piéton de 0,50 m (en travers), sur le
// même véhicule et la même journée.
// Entrée : { id, type: "fleche" | "passage", sequence, date: "AAAA-MM-JJ", vehicule: "clio" | "clio-2026" | "captur-bleu" | "captur-bicolore", note }.
// Les identifiants (photo et séquence) sont toujours des UUID complets, jamais abrégés.
// Les entrées sont fournies par l'auteur ; séquences candidates :
//   Captur 07/07/2025 : 3e50aab5-212a-4cf7-831d-193282c1da57 (D1074), 59d37636-a3e7-4ff5-b9aa-247d490f1e65 (D1074),
//     37d45bb1-1203-488d-b402-fd94ad34eff7 (D968), 3da78010-571d-4914-bb1e-05b8b3c6200a (D968),
//     5a96e3a7-6cf2-49e4-a91f-f45d1790f45b (D931), ac573a37-ba5f-48a0-b3a7-adccdbef6bda (D905)
//   Captur 10/07/2025 : 977431d6-5497-43ab-9de9-ce7224ed98f7, 5100e2d8-6f45-47e2-a2fc-d7f426be0141,
//     6f7e55ef-307c-48c3-b169-18749e1f6bf7 (D974)
//   Captur 11/07/2025 : d14cbdac-64fc-494f-9d9e-d47d31608f2f (D1074)
//   Captur 03/07/2025 : 070975d9-3439-4594-a389-716353c3a6de, 949d82ff-fa2e-4ee5-8f4a-490e2bf5088f (D974),
//     e2d3f867-6449-4a86-9286-a7daea87f966 (D903BIS), 5bab4dc2-17d6-4761-92e5-f046a5a3c133 (A38)
//   Captur 08/10/2025 : 7f8418bb-2aeb-459c-b2b1-748c2944929c
//   Clio 22/05/2025 : 2fd49e78-f25d-410e-bb7f-3268ba5940d7
//   Clio 28/05/2025 : 10b7269a-1e9b-42ef-8ee1-8aeba920eb1e, fedd99c5-dd9d-459f-bd49-968a9cd5b713,
//     3e1d703f-d70c-4fae-8b6c-43e4680727a8
//   Clio 10/06/2025 : 67e2ef09-c1f4-4bfd-8d6e-8fa00b161111, 61b3aa24-0eee-4746-9495-8b5f4edd0915
//   Clio 11/06/2025 : f38f5f71-c766-4a88-a8d7-883cb1b375c7
const MireCalage = [
  { id: "ed8aedc5-91c9-4d7c-bb54-0c6655a92d4c", type: "fleche", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "415604aa-0a13-45c4-a83f-4837bdf66b11", type: "fleche", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "e01d996c-5486-4bcc-a7fa-352425e1d7bd", type: "fleche", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "d5855565-4522-4f2a-a0a2-ad96d57cf5de", type: "fleche", sequence: "59d37636-a3e7-4ff5-b9aa-247d490f1e65", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "69479e0d-55bc-4fc5-bfe6-bff0147bce9b", type: "fleche", sequence: "8c320d70-6214-438e-8820-34601f06c48c", date: "2025-07-15", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "26524969-259c-410d-b215-c249f6718642", type: "fleche", sequence: "59d37636-a3e7-4ff5-b9aa-247d490f1e65", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "3042bcfd-5e3e-429a-89b5-1ba1a0865fae", type: "passage", sequence: "59d37636-a3e7-4ff5-b9aa-247d490f1e65", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "5f00297a-d1ff-4733-a547-b4c746b25720", type: "passage", sequence: "59d37636-a3e7-4ff5-b9aa-247d490f1e65", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "80ea4dd6-f166-4e55-97f3-a5e82c01c87b", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "bc3d3295-3a55-4250-bf23-a77bb75d9e92", type: "passage", sequence: "10b7269a-1e9b-42ef-8ee1-8aeba920eb1e", date: "2025-05-28", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "58722f9e-efea-4517-85e2-7c647ec7fc25", type: "fleche", sequence: "10b7269a-1e9b-42ef-8ee1-8aeba920eb1e", date: "2025-05-28", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "b76034dd-1a59-45f3-b9a3-41a871d0a3e6", type: "fleche", sequence: "10b7269a-1e9b-42ef-8ee1-8aeba920eb1e", date: "2025-05-28", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "50820e61-09be-4bc0-83dc-2e413658911c", type: "fleche", sequence: "10b7269a-1e9b-42ef-8ee1-8aeba920eb1e", date: "2025-05-28", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "f92a8130-0f56-4e3e-985b-2d6111f25fd1", type: "fleche", sequence: "10b7269a-1e9b-42ef-8ee1-8aeba920eb1e", date: "2025-05-28", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "98b7284e-fa27-44e1-83f8-9fb26c339186", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "07321120-8e2a-4362-838c-7627bae31a6b", type: "passage", sequence: "d14cbdac-64fc-494f-9d9e-d47d31608f2f", date: "2025-07-11", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "4ce659c2-c3f0-4d82-8513-ae6babaf9777", type: "passage", sequence: "d14cbdac-64fc-494f-9d9e-d47d31608f2f", date: "2025-07-11", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "7952883f-fd45-43ce-93d2-9c2459d9e975", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "f5ee3be1-f403-44e4-95d4-f1f246c47c19", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "1bcf974c-ef5a-478b-8de5-89015b22eb89", type: "fleche", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "b41059ae-beab-4ae1-9770-d7743865205c", type: "fleche", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "0711a61c-41b9-4d46-9952-d1ae5b6ef2ae", type: "fleche", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "5ca4e014-8a89-4d60-b039-83da167527ec", type: "fleche", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "85aa9fe0-9d27-4c99-a1ba-da83c2092253", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "21bb3030-4f99-426a-b38e-e0f787d0d913", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "453d4449-896e-461e-9bd7-6cf4bb9f6ea5", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "a7a779a1-1ff6-42a8-a9ba-fc731bb345a8", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "74fbd8dc-aeb4-437c-821e-6f602eaa0405", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "8657cd1e-3037-4482-a4ac-25857df0aa85", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "c520466e-6300-4b87-8171-fcd62dc08186", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "76f1854b-d393-4807-900f-6ada54b81de8", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "e4203f33-4046-4ad3-a3a8-cf726490739a", type: "passage", sequence: "7d66f208-acb4-46f6-bb23-65d8717557a7", date: "2026-06-11", vehicule: "clio-2026", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "8df7200f-9d9c-40c0-92a5-50c9f6d7d568", type: "passage", sequence: "d14cbdac-64fc-494f-9d9e-d47d31608f2f", date: "2025-07-11", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "fedcad99-ab94-43c5-8c1a-67686cacf403", type: "passage", sequence: "5100e2d8-6f45-47e2-a2fc-d7f426be0141", date: "2025-07-10", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "71d209c8-0b06-4d17-89d9-7dcb1ab40007", type: "fleche", sequence: "d14cbdac-64fc-494f-9d9e-d47d31608f2f", date: "2025-07-11", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "f091ee2d-4013-4a19-8832-238ab6eac1d4", type: "fleche", sequence: "d14cbdac-64fc-494f-9d9e-d47d31608f2f", date: "2025-07-11", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "282f1698-5c98-431d-a1f6-5a2a11d2e291", type: "fleche", sequence: "d14cbdac-64fc-494f-9d9e-d47d31608f2f", date: "2025-07-11", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "35688fa8-07aa-4c6a-898f-a938eb4bc5ee", type: "fleche", sequence: "5100e2d8-6f45-47e2-a2fc-d7f426be0141", date: "2025-07-10", vehicule: "captur-bicolore", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "d9768c56-115c-46ed-8ec1-224d96d78319", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "87d8efcd-af83-4ffb-9ec3-d80dfd2be87d", type: "passage", sequence: "9b63bfed-48a3-4d9c-87f5-e53b1e352790", date: "2025-05-26", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "4ac27924-66a0-40c0-bdfa-7ce5b6e1dd87", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "44f6ec49-ccdf-46de-874e-dcf84111c9b4", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "6759e274-b583-4d96-89e6-12a2e9e8d6a5", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "50838f69-5a1a-4ec2-a4d7-1b336ec20afd", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "55b9402a-df70-4c75-9a0b-b3315a93ba85", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "ddf3f95a-d871-4d4f-8a20-17c3525f67bf", type: "fleche", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "6e114c78-221d-4897-b6ac-7b11ddce3a3f", type: "fleche", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "cfa9b4df-33ac-4d2e-ba38-03f4fb9cb1cf", type: "fleche", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "744011bc-96c9-47bc-b557-0b2fef3ac06c", type: "fleche", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "5588b97f-0353-40d8-b065-9561be6f1bda", type: "fleche", sequence: "7f8418bb-2aeb-459c-b2b1-748c2944929c", date: "2025-10-08", vehicule: "captur-bicolore", note: "annoncée Clio, mais la fiche STAC dit Captur bicolore (08/10/2025) ; fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "7651752b-6e11-441d-8c11-2583dd02e7d1", type: "fleche", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "9c4c3ff0-7c55-4b8b-bd31-7cbb9a3b61fa", type: "fleche", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "60c92ab8-4bf3-4d88-8520-7a52c10a996c", type: "passage", sequence: "2fd49e78-f25d-410e-bb7f-3268ba5940d7", date: "2025-05-22", vehicule: "clio", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "7c9c9787-e07f-42ee-a707-cf0bcc394093", type: "passage", sequence: "59d37636-a3e7-4ff5-b9aa-247d490f1e65", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "9be986c7-4729-4bb5-b06b-6d3f992b00f7", type: "passage", sequence: "59d37636-a3e7-4ff5-b9aa-247d490f1e65", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "4d3e832d-a71a-4062-ac26-e57d8d55649b", type: "fleche", sequence: "59d37636-a3e7-4ff5-b9aa-247d490f1e65", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "ae477f33-d797-4b9a-822c-4f7ad1130c1d", type: "fleche", sequence: "59d37636-a3e7-4ff5-b9aa-247d490f1e65", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "2eeaf9a8-d1ce-4558-8a7a-94edb96f2339", type: "fleche", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "b9327cc4-a524-40b1-9555-8fc4c5cc663b", type: "fleche", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "45e1ad74-55a3-405f-8e11-bd0287368bd2", type: "fleche", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "9ef5ac1f-49de-4d43-aa14-e79290667a2b", type: "fleche", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "43bb7796-25bd-411f-bf95-11530c8e1203", type: "passage", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "ab6fedac-d717-4ad5-918c-14ddd85b1c03", type: "passage", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "cfed9f8c-1752-4e1f-864d-f0b31e70fc68", type: "passage", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
  { id: "b17965c8-401e-451e-a9af-720f224a1aa5", type: "passage", sequence: "3e50aab5-212a-4cf7-831d-193282c1da57", date: "2025-07-07", vehicule: "captur-bleu", note: "fournie par l'auteur (fiche STAC du 03/12/2026)" },
];
