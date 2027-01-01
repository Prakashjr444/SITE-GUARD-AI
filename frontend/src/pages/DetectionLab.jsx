import { useState, useEffect } from "react";
import Detector from "../components/Detector";
import useApi from "../hooks/useApi";
export default function DetectionLab() {
  const { data } = useApi("/health", 30000);
  return <><h1>AI detection lab</h1>{data && !data.custom_models && <p className="warn">Only the general model is loaded: people and vehicles. Helmet, vest, fire and smoke are not detected until you add trained weights.</p>}<Detector camera="lab" /></>;
}
