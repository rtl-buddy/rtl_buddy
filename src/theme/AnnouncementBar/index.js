import React from 'react';
import useDocusaurusContext from '@docusaurus/useDocusaurusContext';
import {useLocation} from '@docusaurus/router';

export default function AnnouncementBar() {
  const {siteConfig: {baseUrl, customFields}} = useDocusaurusContext();
  const {pathname} = useLocation();
  const {docsVersion, stableMajor, stableUrl, stablePaths} = customFields;
  if (!stableMajor || docsVersion === stableMajor) return null;

  const path = pathname.slice(baseUrl.length).replace(/\/$/, '');
  const target = path && stablePaths.includes(path) ? `${stableUrl}${path}/` : stableUrl;
  const notice = docsVersion === 'dev'
    ? 'You are viewing the development documentation.'
    : `You are viewing archived documentation for ${docsVersion}.`;
  return (
    <aside aria-label="Documentation version" className="alert alert--warning">
      {notice} <a href={target}>Read the latest release ({stableMajor}).</a>
    </aside>
  );
}
