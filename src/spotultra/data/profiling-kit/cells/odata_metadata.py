import xml.etree.ElementTree as ElementTree


def odata_tag(src, prefix, tag):
    return "{" + src["namespaces"][prefix] + "}" + src["elements"][tag]


def odata_aliases(root, src):
    aliases = {}
    for inc in root.iter(odata_tag(src, "edmx", "include")):
        if inc.get(src["attributes"]["alias"]):
            aliases[inc.get(src["attributes"]["alias"])] = inc.get(src["attributes"]["namespace"])
    for schema in root.iter(odata_tag(src, "edm", "schema")):
        if schema.get(src["attributes"]["alias"]):
            aliases[schema.get(src["attributes"]["alias"])] = schema.get(src["attributes"]["namespace"])
    return aliases


def odata_qualified(name, aliases):
    head, _, tail = (name or "").rpartition(".")
    return aliases.get(head, head) + "." + tail if head else (name or "")


def odata_has_term(el, src, aliases):
    return any(odata_qualified(a.get(src["attributes"]["term"]), aliases) == src["aggregation_term"] for a in el.findall(odata_tag(src, "edm", "annotation")))


def odata_type_parts(types, name, src, aliases):
    et = types.get(odata_qualified(name, aliases))
    if et is None:
        return [], [], []
    props, keys, navs = (
        odata_type_parts(types, et.get(src["attributes"]["base_type"]), src, aliases) if et.get(src["attributes"]["base_type"]) else ([], [], [])
    )
    own_keys = [pr.get(src["attributes"]["name"]) for k in et.findall(odata_tag(src, "edm", "key")) for pr in k.findall(odata_tag(src, "edm", "property_ref"))]
    return (props + et.findall(odata_tag(src, "edm", "property")), own_keys or keys, navs + et.findall(odata_tag(src, "edm", "navigation_property")))


def odata_column(p, ordinal, src):
    c = new_column(p.get(src["attributes"]["name"]), ordinal, p.get(src["attributes"]["type"]), src["type_classes"])
    length = p.get(src["attributes"]["max_length"])
    c.update(
        nullable=as_bool(p.get(src["attributes"]["nullable"]) or src["nullable_default"]),
        max_length=None if length == src["unbounded_length"] else as_int(length),
        precision=as_int(p.get(src["attributes"]["precision"])),
        scale=as_int(p.get(src["attributes"]["scale"])),
    )
    return c


def odata_set(m, es, container_name, container_agg, targets, types, src, aliases):
    props, keys, navs = odata_type_parts(types, es.get(src["attributes"]["entity_type"]), src, aliases)
    name = es.get(src["attributes"]["name"])
    o = new_object("", name, src["object_type"], False)
    o["columns"] = [odata_column(p, i, src) for i, p in enumerate(props, 1)]
    if keys:
        o["keys"].append({"name": src["key_type"], "type": src["key_type"], "columns": keys})
    m["objects"][o["key"]] = o
    if container_agg or odata_has_term(es, src, aliases) or container_name + "/" + name in targets:
        m["aggregation"]["sets"].append(name)
    bindings = {b.get(src["attributes"]["path"]): b.get(src["attributes"]["target"]) for b in es.findall(odata_tag(src, "edm", "navigation_property_binding"))}
    for nav in navs:
        target = bindings.get(nav.get(src["attributes"]["name"]))
        if not target or (nav.get(src["attributes"]["type"]) or "").startswith(src["collection_prefix"]):
            continue
        rcs = nav.findall(odata_tag(src, "edm", "referential_constraint"))
        m["foreign_keys"].append(
            {
                "name": nav.get(src["attributes"]["name"]),
                "from": o["key"],
                "from_columns": [rc.get(src["attributes"]["property"]) for rc in rcs],
                "to": object_key("", target.split("/")[-1]),
                "to_columns": [rc.get(src["attributes"]["referenced_property"]) for rc in rcs],
                "enabled": None,
                "trusted": None,
            }
        )


def model_odata(m, text, src):
    root = ElementTree.fromstring(text.encode())
    aliases = odata_aliases(root, src)
    types, targets = {}, set()
    for anns in root.iter(odata_tag(src, "edm", "annotations")):
        if odata_has_term(anns, src, aliases):
            head, _, tail = (anns.get(src["attributes"]["target"]) or "").partition("/")
            targets.add(odata_qualified(head, aliases) + ("/" + tail if tail else ""))
    schemas = list(root.iter(odata_tag(src, "edm", "schema")))
    for schema in schemas:
        for et in schema.findall(odata_tag(src, "edm", "entity_type")):
            types[schema.get(src["attributes"]["namespace"]) + "." + et.get(src["attributes"]["name"])] = et
    for schema in schemas:
        for container in schema.findall(odata_tag(src, "edm", "entity_container")):
            cname = schema.get(src["attributes"]["namespace"]) + "." + container.get(src["attributes"]["name"])
            container_agg = odata_has_term(container, src, aliases) or cname in targets
            m["aggregation"]["all"] = m["aggregation"]["all"] or container_agg
            for es in container.findall(odata_tag(src, "edm", "entity_set")):
                odata_set(m, es, cname, container_agg, targets, types, src, aliases)
